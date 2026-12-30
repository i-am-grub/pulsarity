"""In-memory rate limiting and progressive lockout for authentication endpoints."""

from __future__ import annotations

import ipaddress
import math
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import TYPE_CHECKING, final

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pulsarity._core.utils.config import IPNetwork

type _IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _parse_ip_address(raw: str) -> _IPAddress | None:
    """Parse an IPv4/IPv6 address, normalizing IPv4-mapped IPv6 to IPv4."""
    stripped = raw.strip()

    if not stripped:
        return None

    try:
        addr = ipaddress.ip_address(stripped)
    except ValueError:
        return None

    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        return addr.ipv4_mapped

    return addr


def _is_trusted_proxy(addr: _IPAddress, trusted_proxies: Sequence[IPNetwork]) -> bool:
    """Return whether ``addr`` belongs to any configured trusted proxy network."""
    return any(
        addr.version == network.version and addr in network
        for network in trusted_proxies
    )


def resolve_client_ip(
    peer_host: str | None,
    forwarded_for_headers: Sequence[str],
    trusted_proxies: Sequence[IPNetwork],
) -> str:
    """Resolve the effective client IP for rate limiting.

    Ignores ``X-Forwarded-For`` unless the direct peer belongs to
    ``trusted_proxies``. When the direct peer is trusted, walks the forwarded
    chain from right to left and returns the first untrusted IP address so
    client-prepended spoofed entries cannot bypass rate limits.

    Args:
        peer_host: Direct peer host string from the ASGI connection scope.
        forwarded_for_headers: Raw ``X-Forwarded-For`` header values in order.
        trusted_proxies: Parsed IPv4/IPv6 networks of trusted reverse proxies.

    Returns:
        Canonical client IP string, or ``"unknown"`` when no peer host exists.
    """
    if peer_host is None or not peer_host:
        return "unknown"

    peer_addr = _parse_ip_address(peer_host)

    if (
        peer_addr is None
        or not trusted_proxies
        or not _is_trusted_proxy(peer_addr, trusted_proxies)
    ):
        return str(peer_addr) if peer_addr is not None else peer_host

    hops: list[str] = []

    for header in forwarded_for_headers:
        hops.extend(header.split(","))

    if not hops:
        return str(peer_addr)

    resolved: _IPAddress = peer_addr

    for raw_hop in reversed(hops):
        hop_addr = _parse_ip_address(raw_hop)

        if hop_addr is None:
            return str(resolved)

        resolved = hop_addr

        if not _is_trusted_proxy(hop_addr, trusted_proxies):
            return str(hop_addr)

    return str(resolved)


@dataclass(frozen=True, slots=True, kw_only=True)
class RateLimitConfig:
    """Configuration thresholds for authentication rate limiting."""

    ip_max_attempts: int = 20
    """Maximum authentication attempts allowed per client IP within `ip_window_sec`."""
    ip_window_sec: float = 60.0
    """Sliding window duration in seconds for per-IP attempt tracking."""
    account_max_failures: int = 5
    """Failed or concurrent attempts per account before lockout engages."""
    account_window_sec: float = 300.0
    """Inactivity window in seconds after which stale account failures expire."""
    lockout_base_sec: float = 15.0
    """Initial account lockout duration in seconds; doubles on repeated failures."""
    lockout_max_sec: float = 900.0
    """Upper bound in seconds for exponential account lockout."""
    max_tracked_keys: int = 10_000
    """Maximum entries retained in each per-IP and per-account tracking table."""

    def __post_init__(self) -> None:
        """Validate that all numeric thresholds are within valid bounds."""
        if self.ip_max_attempts < 1:
            msg = "ip_max_attempts must be >= 1"
            raise ValueError(msg)

        if self.ip_window_sec <= 0:
            msg = "ip_window_sec must be > 0"
            raise ValueError(msg)

        if self.account_max_failures < 1:
            msg = "account_max_failures must be >= 1"
            raise ValueError(msg)

        if self.account_window_sec <= 0:
            msg = "account_window_sec must be > 0"
            raise ValueError(msg)

        if self.lockout_base_sec <= 0:
            msg = "lockout_base_sec must be > 0"
            raise ValueError(msg)

        if self.lockout_max_sec < self.lockout_base_sec:
            msg = "lockout_max_sec must be >= lockout_base_sec"
            raise ValueError(msg)

        if self.max_tracked_keys < 1:
            msg = "max_tracked_keys must be >= 1"
            raise ValueError(msg)


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Outcome of a rate-limit reservation check."""

    allowed: bool
    """Whether the authentication attempt is permitted to proceed."""
    retry_after_sec: int = 0
    """Whole seconds the caller should wait before retrying when rejected."""


@final
class _AccountState:
    """Mutable failure, in-flight, and lockout state for a single account key."""

    __slots__ = ("failures", "in_flight", "last_attempt", "locked_until")

    def __init__(self) -> None:
        """Initialize an empty account tracking record."""
        self.failures: int = 0
        """Consecutive failed attempts recorded in the current window."""
        self.in_flight: int = 0
        """Currently executing authentication attempts for this account."""
        self.last_attempt: float = 0.0
        """Monotonic timestamp of the most recent attempt or failure."""
        self.locked_until: float = 0.0
        """Monotonic timestamp until which further attempts are rejected."""


@final
class AuthRateLimiter:
    """Thread-safe in-memory per-IP and per-account authentication rate limiter.

    Reserves slots prior to password verification so parallel bursts cannot
    bypass thresholds, and keys account tracking by submitted identifier so
    existing and non-existent accounts behave identically.
    """

    __slots__ = ("_accounts", "_clock", "_config", "_ip_attempts", "_lock")

    def __init__(
        self,
        config: RateLimitConfig | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize the limiter with thresholds and a monotonic clock.

        Args:
            config: Rate-limit thresholds; defaults to ``RateLimitConfig()``.
            clock: Monotonic clock returning elapsed seconds.
        """
        self._config: RateLimitConfig = config or RateLimitConfig()
        """Threshold configuration for IP windows and account lockouts."""
        self._clock: Callable[[], float] = clock
        """Monotonic clock callable returning current seconds."""
        self._lock: threading.Lock = threading.Lock()
        """Guard for free-threaded Python safety across concurrent callers."""
        self._ip_attempts: dict[str, deque[float]] = {}
        """Per-IP sliding window of recent attempt timestamps."""
        self._accounts: dict[str, _AccountState] = {}
        """Per-account failure, in-flight, and lockout tracking state."""

    def _is_account_expired(self, state: _AccountState, now: float) -> bool:
        """Return whether an idle account record has aged past its window."""
        return (
            state.in_flight == 0
            and now >= state.locked_until
            and (now - state.last_attempt) >= self._config.account_window_sec
        )

    def _check_ip_limit(self, client_ip: str, now: float) -> int:
        """Return seconds to wait for ``client_ip``, or 0 if permitted."""
        timestamps = self._ip_attempts.get(client_ip)

        if timestamps is None:
            return 0

        cutoff = now - self._config.ip_window_sec

        while timestamps and timestamps[0] <= cutoff:
            timestamps.popleft()

        if not timestamps:
            del self._ip_attempts[client_ip]
            return 0

        if len(timestamps) >= self._config.ip_max_attempts:
            return max(1, math.ceil(timestamps[0] + self._config.ip_window_sec - now))

        return 0

    def _check_account_limit(self, account_key: str, now: float) -> int:
        """Return seconds to wait for ``account_key``, or 0 if permitted."""
        state = self._accounts.get(account_key)

        if state is None:
            return 0

        if self._is_account_expired(state, now):
            del self._accounts[account_key]
            return 0

        if now < state.locked_until:
            return max(1, math.ceil(state.locked_until - now))

        max_concurrent = max(1, self._config.account_max_failures - state.failures)

        if state.in_flight >= max_concurrent:
            return max(1, math.ceil(self._config.lockout_base_sec))

        return 0

    def _evict_stale_ips(self, now: float) -> None:
        """Drop expired IP buckets and enforce ``max_tracked_keys``."""
        cutoff = now - self._config.ip_window_sec
        expired = [
            key
            for key, timestamps in self._ip_attempts.items()
            if timestamps[-1] <= cutoff
        ]

        for key in expired:
            del self._ip_attempts[key]

        if len(self._ip_attempts) >= self._config.max_tracked_keys:
            del self._ip_attempts[next(iter(self._ip_attempts))]

    def _evict_stale_accounts(self, now: float) -> None:
        """Drop expired account buckets and enforce ``max_tracked_keys``."""
        expired = [
            key
            for key, state in self._accounts.items()
            if self._is_account_expired(state, now)
        ]

        for key in expired:
            del self._accounts[key]

        if len(self._accounts) >= self._config.max_tracked_keys:
            evict_key = next(
                (key for key, state in self._accounts.items() if state.in_flight == 0),
                next(iter(self._accounts)),
            )
            del self._accounts[evict_key]

    def _reserve(self, client_ip: str, account_key: str, now: float) -> None:
        """Record an IP attempt timestamp and reserve an account in-flight slot."""
        timestamps = self._ip_attempts.pop(client_ip, None)

        if timestamps is None:
            if len(self._ip_attempts) >= self._config.max_tracked_keys:
                self._evict_stale_ips(now)

            timestamps = deque()

        timestamps.append(now)
        self._ip_attempts[client_ip] = timestamps

        state = self._accounts.pop(account_key, None)

        if state is None:
            if len(self._accounts) >= self._config.max_tracked_keys:
                self._evict_stale_accounts(now)

            state = _AccountState()

        state.in_flight += 1
        state.last_attempt = now
        self._accounts[account_key] = state

    def check_and_reserve(self, client_ip: str, account_key: str) -> RateLimitDecision:
        """Check IP and account limits and reserve an in-flight slot if allowed.

        Args:
            client_ip: Direct peer IP address for the request.
            account_key: Normalized account bucket key (e.g., ``login:alice``).

        Returns:
            A ``RateLimitDecision`` indicating whether the attempt may proceed.
        """
        with self._lock:
            now = self._clock()
            ip_retry = self._check_ip_limit(client_ip, now)
            account_retry = self._check_account_limit(account_key, now)
            retry_after = max(ip_retry, account_retry)

            if retry_after > 0:
                return RateLimitDecision(allowed=False, retry_after_sec=retry_after)

            self._reserve(client_ip, account_key, now)
            return RateLimitDecision(allowed=True)

    def record_success(self, account_key: str) -> None:
        """Release an in-flight slot and clear failure/lockout state for an account.

        Args:
            account_key: Account bucket key previously passed to
                ``check_and_reserve``.
        """
        with self._lock:
            state = self._accounts.get(account_key)

            if state is None:
                return

            state.in_flight = max(0, state.in_flight - 1)
            state.failures = 0
            state.locked_until = 0.0

            if state.in_flight == 0:
                del self._accounts[account_key]

    def record_failure(self, account_key: str) -> None:
        """Release an in-flight slot and record a failed authentication attempt.

        Applies exponential lockout once consecutive failures reach
        ``account_max_failures``.

        Args:
            account_key: Account bucket key previously passed to
                ``check_and_reserve``.
        """
        with self._lock:
            now = self._clock()
            state = self._accounts.get(account_key)

            if state is None:
                return

            state.in_flight = max(0, state.in_flight - 1)
            state.failures += 1
            state.last_attempt = now

            if state.failures >= self._config.account_max_failures:
                exponent = min(state.failures - self._config.account_max_failures, 30)
                lockout_sec = min(
                    self._config.lockout_max_sec,
                    self._config.lockout_base_sec * (2**exponent),
                )
                state.locked_until = now + lockout_sec

    def release(self, account_key: str) -> None:
        """Release an in-flight slot without recording a success or failure.

        Use in ``finally`` blocks when verification aborts due to cancellation
        or an unexpected exception.

        Args:
            account_key: Account bucket key previously passed to
                ``check_and_reserve``.
        """
        with self._lock:
            state = self._accounts.get(account_key)

            if state is None:
                return

            state.in_flight = max(0, state.in_flight - 1)

            if state.in_flight == 0 and state.failures == 0:
                del self._accounts[account_key]
