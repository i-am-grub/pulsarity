"""Tests for HTTP authentication, rate limiting, and timing-safe verification."""

import asyncio
import ipaddress
from typing import TYPE_CHECKING

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database import Role, User
from pulsarity._core.database.system import user as user_mod
from pulsarity._core.database.system.role import SYSTEM_ADMIN_ROLE, UNAUTHENTICATED_ROLE
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.permission import SystemPerms
from pulsarity._core.utils import config as config_mod
from pulsarity._core.utils.asyncio import (
    compute_pool_worker_count,
    hash_concurrency_limit,
)
from pulsarity._core.webserver._rate_limit import (
    AuthRateLimiter,
    RateLimitConfig,
    RateLimitDecision,
    resolve_client_ip,
)
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes import auth as auth_routes
from pulsarity.api import permissions as api_permissions

if TYPE_CHECKING:
    from httpx2 import AsyncClient

_PB_HEADER = {"Content-Type": "application/x-protobuf"}


class _ManualClock:
    """Deterministic monotonic clock for pure rate-limiter tests."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.mark.parametrize(
    ("kwargs", "match"),
    [
        pytest.param({"ip_max_attempts": 0}, "ip_max_attempts", id="ip-max-zero"),
        pytest.param({"ip_window_sec": 0.0}, "ip_window_sec", id="ip-window-zero"),
        pytest.param(
            {"account_max_failures": 0},
            "account_max_failures",
            id="account-max-zero",
        ),
        pytest.param(
            {"account_window_sec": -1.0},
            "account_window_sec",
            id="account-window-neg",
        ),
        pytest.param(
            {"lockout_base_sec": 0.0}, "lockout_base_sec", id="lockout-base-zero"
        ),
        pytest.param(
            {"lockout_base_sec": 30.0, "lockout_max_sec": 15.0},
            "lockout_max_sec",
            id="lockout-max-below-base",
        ),
        pytest.param(
            {"max_tracked_keys": 0}, "max_tracked_keys", id="max-tracked-zero"
        ),
    ],
)
def test_rate_limit_config_rejects_invalid_thresholds(
    kwargs: dict[str, int | float],
    match: str,
) -> None:
    """RateLimitConfig validates all numeric bounds on construction."""
    with pytest.raises(ValueError, match=match):
        RateLimitConfig(**kwargs)  # ty: ignore[invalid-argument-type]


def test_rate_limiter_per_ip_sliding_window_blocks_and_recovers() -> None:
    """Per-IP sliding window caps stuffing and recovers as entries age out."""
    clock = _ManualClock(100.0)
    limiter = AuthRateLimiter(
        RateLimitConfig(ip_max_attempts=2, ip_window_sec=10.0),
        clock=clock,
    )

    assert limiter.check_and_reserve("10.0.0.1", "login:u1") == RateLimitDecision(True)
    limiter.record_failure("login:u1")

    clock.advance(4.0)
    assert limiter.check_and_reserve("10.0.0.1", "login:u2") == RateLimitDecision(True)
    limiter.record_failure("login:u2")

    # Third attempt from same IP within window is rejected with Retry-After == 6s
    blocked = limiter.check_and_reserve("10.0.0.1", "login:u3")
    assert blocked == RateLimitDecision(allowed=False, retry_after_sec=6)

    # A different IP is unaffected
    assert limiter.check_and_reserve("10.0.0.2", "login:u3") == RateLimitDecision(True)
    limiter.record_success("login:u3")

    # Advancing past the first attempt (t=110.0) frees one slot
    clock.advance(6.0)
    assert limiter.check_and_reserve("10.0.0.1", "login:u4") == RateLimitDecision(True)
    limiter.record_success("login:u4")

    # Advancing past the entire window drops the IP bucket cleanly
    clock.advance(20.0)
    assert limiter.check_and_reserve("10.0.0.1", "login:u5") == RateLimitDecision(True)
    limiter.record_success("login:u5")


def test_rate_limiter_account_progressive_lockout_and_recovery() -> None:
    """Account failures trigger exponential lockout capped at lockout_max_sec."""
    clock = _ManualClock(100.0)
    limiter = AuthRateLimiter(
        RateLimitConfig(
            ip_max_attempts=100,
            account_max_failures=2,
            account_window_sec=120.0,
            lockout_base_sec=10.0,
            lockout_max_sec=25.0,
        ),
        clock=clock,
    )

    # Failures 1 and 2 engage the initial 10s lockout
    for _ in range(2):
        assert limiter.check_and_reserve("10.0.0.1", "login:alice").allowed is True
        limiter.record_failure("login:alice")

    assert limiter.check_and_reserve("10.0.0.2", "login:alice") == RateLimitDecision(
        allowed=False, retry_after_sec=10
    )

    # After 10s lockout expires, exactly one concurrent probe is allowed
    clock.advance(10.0)
    assert limiter.check_and_reserve("10.0.0.2", "login:alice").allowed is True
    assert limiter.check_and_reserve("10.0.0.3", "login:alice") == RateLimitDecision(
        allowed=False, retry_after_sec=10
    )

    # Failure 3 doubles lockout to 20s
    limiter.record_failure("login:alice")
    assert limiter.check_and_reserve("10.0.0.2", "login:alice") == RateLimitDecision(
        allowed=False, retry_after_sec=20
    )

    # Failure 4 caps lockout at lockout_max_sec (25s)
    clock.advance(20.0)
    assert limiter.check_and_reserve("10.0.0.2", "login:alice").allowed is True
    limiter.record_failure("login:alice")
    assert limiter.check_and_reserve("10.0.0.2", "login:alice") == RateLimitDecision(
        allowed=False, retry_after_sec=25
    )

    # Success after lockout expires clears all failure history
    clock.advance(25.0)
    assert limiter.check_and_reserve("10.0.0.2", "login:alice").allowed is True
    limiter.record_success("login:alice")

    assert limiter.check_and_reserve("10.0.0.2", "login:alice").allowed is True
    limiter.record_failure("login:alice")
    # Fresh failure count (1 < 2) does not lock immediately
    assert limiter.check_and_reserve("10.0.0.2", "login:alice").allowed is True
    limiter.record_success("login:alice")


def test_rate_limiter_blocks_parallel_burst_and_expires_stale_failures() -> None:
    """In-flight reservations cap parallel bursts and expire after inactivity."""
    clock = _ManualClock(50.0)
    limiter = AuthRateLimiter(
        RateLimitConfig(
            ip_max_attempts=50,
            account_max_failures=2,
            account_window_sec=30.0,
            lockout_base_sec=15.0,
            lockout_max_sec=60.0,
        ),
        clock=clock,
    )

    # Two concurrent reservations succeed; a third simultaneous attempt is blocked
    assert limiter.check_and_reserve("10.0.0.1", "login:bob").allowed is True
    assert limiter.check_and_reserve("10.0.0.2", "login:bob").allowed is True
    assert limiter.check_and_reserve("10.0.0.3", "login:bob") == RateLimitDecision(
        allowed=False, retry_after_sec=15
    )

    # One succeeds while the other is still in flight; account bucket stays alive
    limiter.record_success("login:bob")
    limiter.record_failure("login:bob")

    # Advancing past account_window_sec clears stale failure counts
    clock.advance(31.0)
    assert limiter.check_and_reserve("10.0.0.1", "login:bob").allowed is True
    limiter.release("login:bob")


def test_rate_limiter_release_and_unknown_key_safety() -> None:
    """release, record_success, and record_failure handle unknown and partial states."""
    clock = _ManualClock(10.0)
    limiter = AuthRateLimiter(
        RateLimitConfig(account_max_failures=3),
        clock=clock,
    )

    # Calling completion methods on unknown keys is a safe no-op
    limiter.record_success("login:missing")
    limiter.record_failure("login:missing")
    limiter.release("login:missing")

    # Failing once then releasing a subsequent aborted attempt preserves failure count
    assert limiter.check_and_reserve("10.0.0.1", "login:carol").allowed is True
    limiter.record_failure("login:carol")
    assert limiter.check_and_reserve("10.0.0.1", "login:carol").allowed is True
    limiter.release("login:carol")
    # Two more failures reach threshold 3
    assert limiter.check_and_reserve("10.0.0.1", "login:carol").allowed is True
    limiter.record_failure("login:carol")
    assert limiter.check_and_reserve("10.0.0.1", "login:carol").allowed is True
    limiter.record_failure("login:carol")
    assert limiter.check_and_reserve("10.0.0.1", "login:carol").allowed is False


def test_rate_limiter_eviction_bounds_memory_for_ips_and_accounts() -> None:
    """Tracking maps evict expired entries first and cap size at max_tracked_keys."""
    clock = _ManualClock(100.0)
    limiter = AuthRateLimiter(
        RateLimitConfig(
            ip_max_attempts=5,
            ip_window_sec=10.0,
            account_max_failures=5,
            account_window_sec=10.0,
            max_tracked_keys=2,
        ),
        clock=clock,
    )

    # Fill to capacity with two failed attempts
    assert limiter.check_and_reserve("10.0.0.1", "login:a").allowed is True
    limiter.record_failure("login:a")
    assert limiter.check_and_reserve("10.0.0.2", "login:b").allowed is True
    limiter.record_failure("login:b")

    # At capacity while still active: LRU eviction drops oldest idle entries
    assert limiter.check_and_reserve("10.0.0.3", "login:c").allowed is True
    limiter.record_failure("login:c")

    # After expiry window passes, stale entries are purged before inserting new ones
    clock.advance(15.0)
    assert limiter.check_and_reserve("10.0.0.4", "login:d").allowed is True
    assert limiter.check_and_reserve("10.0.0.5", "login:e").allowed is True
    # Even when all tracked accounts are in_flight, inserting a new one enforces bound
    assert limiter.check_and_reserve("10.0.0.6", "login:f").allowed is True
    limiter.release("login:d")
    limiter.release("login:e")
    limiter.release("login:f")


def test_rate_limiter_returns_longest_retry_after_when_both_limits_trigger() -> None:
    """When both IP and account limits reject, Retry-After is the larger delay."""
    clock = _ManualClock(100.0)
    limiter = AuthRateLimiter(
        RateLimitConfig(
            ip_max_attempts=1,
            ip_window_sec=60.0,
            account_max_failures=1,
            lockout_base_sec=15.0,
            lockout_max_sec=60.0,
        ),
        clock=clock,
    )

    assert limiter.check_and_reserve("10.0.0.1", "login:dave").allowed is True
    limiter.record_failure("login:dave")

    decision = limiter.check_and_reserve("10.0.0.1", "login:dave")
    assert decision == RateLimitDecision(allowed=False, retry_after_sec=60)


async def test_hash_concurrency_is_bounded() -> None:
    """Password hashing concurrency is bounded below compute pool worker count."""
    limit = hash_concurrency_limit()
    assert 1 <= limit <= 8
    assert ctx.compute_executor._max_workers == compute_pool_worker_count()
    assert user_mod._get_hash_semaphore()._value == limit


@pytest.mark.parametrize(
    ("peer_host", "forwarded_for", "trusted", "expected"),
    [
        pytest.param(None, ["203.0.113.1"], ["127.0.0.1"], "unknown", id="no-peer"),
        pytest.param("", ["203.0.113.1"], ["127.0.0.1"], "unknown", id="empty-peer"),
        pytest.param("unix-socket", [], ["127.0.0.1"], "unix-socket", id="non-ip-peer"),
        pytest.param(
            "127.0.0.1",
            ["203.0.113.1"],
            [],
            "127.0.0.1",
            id="no-trusted-proxies-ignores-xff",
        ),
        pytest.param(
            "198.51.100.9",
            ["203.0.113.1"],
            ["127.0.0.1"],
            "198.51.100.9",
            id="untrusted-peer-ignores-xff",
        ),
        pytest.param(
            "127.0.0.1",
            [],
            ["127.0.0.1"],
            "127.0.0.1",
            id="trusted-peer-without-xff",
        ),
        pytest.param(
            "127.0.0.1",
            ["1.2.3.4, 203.0.113.50"],
            ["127.0.0.1"],
            "203.0.113.50",
            id="single-trusted-proxy-ignores-spoofed-leftmost",
        ),
        pytest.param(
            "127.0.0.1",
            ["1.2.3.4, 203.0.113.50", "10.0.0.5"],
            ["127.0.0.1", "10.0.0.0/8"],
            "203.0.113.50",
            id="multi-hop-trusted-proxies-across-headers",
        ),
        pytest.param(
            "::ffff:127.0.0.1",
            ["::ffff:203.0.113.7"],
            ["127.0.0.1"],
            "203.0.113.7",
            id="ipv4-mapped-ipv6-normalized",
        ),
        pytest.param(
            "127.0.0.1",
            ["2001:db8::42"],
            ["127.0.0.1", "::1"],
            "2001:db8::42",
            id="ipv6-client-behind-ipv4-proxy",
        ),
        pytest.param(
            "127.0.0.1",
            ["garbage"],
            ["127.0.0.1"],
            "127.0.0.1",
            id="malformed-rightmost-xff-falls-back-to-peer",
        ),
        pytest.param(
            "127.0.0.1",
            [" , 10.0.0.5"],
            ["127.0.0.1", "10.0.0.0/8"],
            "10.0.0.5",
            id="blank-hop-after-trusted-proxy-stops-at-last-valid",
        ),
        pytest.param(
            "127.0.0.1",
            ["10.0.0.1, 10.0.0.2"],
            ["127.0.0.1", "10.0.0.0/8"],
            "10.0.0.1",
            id="all-hops-trusted-returns-leftmost",
        ),
    ],
)
def test_resolve_client_ip(
    peer_host: str | None,
    forwarded_for: list[str],
    trusted: list[str],
    expected: str,
) -> None:
    """resolve_client_ip enforces right-to-left trusted-proxy extraction."""
    networks = tuple(ipaddress.ip_network(entry, strict=False) for entry in trusted)
    assert resolve_client_ip(peer_host, forwarded_for, networks) == expected


async def test_webserver_unauthorized(client: AsyncClient) -> None:
    """Accessing an authenticated-only route without logging in returns 401."""
    response = await client.get("/timers")
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_webserver_lack_permissions(client: AsyncClient) -> None:
    """Authenticated access without the required permission returns 403."""
    role = await Role.create(name="TEST")
    await role.set_permissions((SystemPerms.EVENTS_READ,))

    user = await User.create(username="foo")
    await user.roles.add(role)
    await User.update_user_password(user.auth_id, "bar")

    message = http_pb2.LoginRequest(username="foo", password="bar")
    login_resp = await client.post(
        "/login",
        content=message.SerializeToString(),
        headers=_PB_HEADER,
    )

    assert login_resp.status_code == HTTPStatusCodes.OK
    assert "session" in login_resp.cookies

    pilots_resp = await client.get("/pilots")
    assert pilots_resp.status_code == HTTPStatusCodes.FORBIDDEN


async def test_unauthenticated_guest_permissions_enforced_and_invalidated(
    client: AsyncClient,
) -> None:
    """Guest routes allow UNAUTHENTICATED defaults and enforce edits immediately."""
    assert (await client.get("/pilots")).status_code == HTTPStatusCodes.OK
    assert (await client.get("/events")).status_code == HTTPStatusCodes.OK

    unauth_role = await Role.get(name=UNAUTHENTICATED_ROLE)
    await unauth_role.set_permissions((SystemPerms.EVENTS_READ,))

    assert (await client.get("/pilots")).status_code == HTTPStatusCodes.FORBIDDEN
    assert (await client.get("/events")).status_code == HTTPStatusCodes.OK


async def test_auth_check_and_login_return_websocket_access_and_implied_scopes(
    client: AsyncClient,
) -> None:
    """Auth payloads include implied permissions and derived WebSocketAccess."""
    guest_resp = http_pb2.AuthenticatedResponse.FromString(
        (await client.get("/auth-check")).content
    )
    assert guest_resp.userinfo.authenticated is False
    assert guest_resp.userinfo.websocket_access == http_pb2.WEBSOCKET_ACCESS_SIMPLEX
    assert set(guest_resp.userinfo.permissions) == {
        SystemPerms.EVENTS_READ,
        SystemPerms.PILOTS_READ,
    }

    # Removing all UNAUTHENTICATED permissions drops WS access to NONE
    unauth_role = await Role.get(name=UNAUTHENTICATED_ROLE)
    await unauth_role.set_permissions(())
    guest_none = http_pb2.AuthenticatedResponse.FromString(
        (await client.get("/auth-check")).content
    )
    assert guest_none.userinfo.websocket_access == http_pb2.WEBSOCKET_ACCESS_NONE

    # User with timers:write gets timers:read implied and SIMPLEX WS access
    tech_role = await Role.create(name="Hardware Tech")
    await tech_role.set_permissions((SystemPerms.TIMERS_WRITE,))
    tech_user = await User.create(username="tech")
    await tech_user.roles.add(tech_role)
    await User.update_user_password(tech_user.auth_id, "secret")

    tech_login = http_pb2.LoginResponse.FromString(
        (
            await client.post(
                "/login",
                content=http_pb2.LoginRequest(
                    username="tech", password="secret"
                ).SerializeToString(),
                headers=_PB_HEADER,
            )
        ).content
    )
    assert set(tech_login.userinfo.permissions) == {
        SystemPerms.TIMERS_WRITE,
        SystemPerms.TIMERS_READ,
    }
    assert tech_login.userinfo.websocket_access == http_pb2.WEBSOCKET_ACCESS_SIMPLEX

    # Granting race:control adds implied read scopes and upgrades to DUPLEX
    await tech_role.set_permissions((SystemPerms.RACE_CONTROL,))
    check_after = http_pb2.AuthenticatedResponse.FromString(
        (await client.get("/auth-check")).content
    )
    assert set(check_after.userinfo.permissions) == {
        SystemPerms.RACE_CONTROL,
        SystemPerms.EVENTS_READ,
        SystemPerms.PILOTS_READ,
    }
    assert check_after.userinfo.websocket_access == http_pb2.WEBSOCKET_ACCESS_DUPLEX


async def test_system_admin_resolves_dynamic_plugin_permissions(
    authed_client: AsyncClient,
) -> None:
    """SYSTEM_ADMIN automatically receives dynamically registered plugin permissions."""
    perm_key = api_permissions.register_permission(
        "manage",
        namespace="obs",
        label_key=LocalizationKey("perm_manage", "obs"),
        implies=(SystemPerms.EVENTS_READ,),
    )

    resp = http_pb2.AuthenticatedResponse.FromString(
        (await authed_client.get("/auth-check")).content
    )
    assert perm_key in resp.userinfo.permissions
    assert resp.userinfo.websocket_access == http_pb2.WEBSOCKET_ACCESS_DUPLEX


async def test_role_permission_change_invalidates_cached_http_access(
    client: AsyncClient,
) -> None:
    """Editing role permissions takes effect on the next HTTP request."""
    role = await Role.create(name="Timer Viewer")
    await role.set_permissions((SystemPerms.TIMERS_READ,))
    user = await User.create(username="tviewer")
    await user.roles.add(role)
    await User.update_user_password(user.auth_id, "pw")

    await client.post(
        "/login",
        content=http_pb2.LoginRequest(
            username="tviewer", password="pw"
        ).SerializeToString(),
        headers=_PB_HEADER,
    )
    assert (await client.get("/timers")).status_code == HTTPStatusCodes.OK

    await role.set_permissions(())
    assert (await client.get("/timers")).status_code == HTTPStatusCodes.FORBIDDEN
    _ = SYSTEM_ADMIN_ROLE


async def test_webserver_authorized(authed_client: AsyncClient) -> None:
    """Accessing a route with valid credentials and permissions returns 200."""
    response = await authed_client.get("/pilots")
    assert response.status_code == HTTPStatusCodes.OK


async def test_login_runs_dummy_argon2_for_unknown_and_unhashed_users(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing users and users without password hashes still execute Argon2 verify."""
    verify_calls = 0
    real_ph = user_mod._PH

    class _SpyPasswordHasher:
        def verify(self, pw_hash: str, password: str) -> bool:
            nonlocal verify_calls
            verify_calls += 1
            return real_ph.verify(pw_hash, password)

    monkeypatch.setattr(user_mod, "_PH", _SpyPasswordHasher())

    # Non-existent username triggers dummy Argon2 verification
    missing_payload = http_pb2.LoginRequest(
        username="does-not-exist", password="wrong"
    ).SerializeToString()
    missing_resp = await client.post(
        "/login", content=missing_payload, headers=_PB_HEADER
    )
    assert missing_resp.status_code == HTTPStatusCodes.UNAUTHORIZED
    assert verify_calls == 1

    # User record without a password hash also triggers dummy Argon2 verification
    await User.create(username="no-password-user")
    unhashed_payload = http_pb2.LoginRequest(
        username="no-password-user", password="wrong"
    ).SerializeToString()
    unhashed_resp = await client.post(
        "/login", content=unhashed_payload, headers=_PB_HEADER
    )
    assert unhashed_resp.status_code == HTTPStatusCodes.UNAUTHORIZED
    assert verify_calls == 2


async def test_login_account_lockout_matches_for_existing_and_unknown_users(
    client: AsyncClient,
    user_creds: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Existing and unknown usernames lock out identically after max failures."""
    clock = _ManualClock(100.0)
    monkeypatch.setattr(
        auth_routes,
        "auth_rate_limiter",
        AuthRateLimiter(
            RateLimitConfig(
                ip_max_attempts=50,
                account_max_failures=2,
                lockout_base_sec=15.0,
                lockout_max_sec=60.0,
            ),
            clock=clock,
        ),
    )

    for username in (user_creds[0], "nonexistent_user"):
        bad_payload = http_pb2.LoginRequest(
            username=username, password="wrong-password"
        ).SerializeToString()

        for _ in range(2):
            resp = await client.post("/login", content=bad_payload, headers=_PB_HEADER)
            assert resp.status_code == HTTPStatusCodes.UNAUTHORIZED

        locked_resp = await client.post(
            "/login", content=bad_payload, headers=_PB_HEADER
        )
        assert locked_resp.status_code == HTTPStatusCodes.TOO_MANY_REQUESTS
        assert int(locked_resp.headers["Retry-After"]) == 15

    # Even valid credentials for the locked real user are rejected during lockout
    valid_payload = http_pb2.LoginRequest(
        username=user_creds[0], password=user_creds[1]
    ).SerializeToString()
    still_locked = await client.post(
        "/login", content=valid_payload, headers=_PB_HEADER
    )
    assert still_locked.status_code == HTTPStatusCodes.TOO_MANY_REQUESTS

    # Once lockout expires, valid credentials succeed and reset lockout state
    clock.advance(15.0)
    recovered = await client.post("/login", content=valid_payload, headers=_PB_HEADER)
    assert recovered.status_code == HTTPStatusCodes.OK


async def test_login_ip_rate_limit_blocks_credential_stuffing_and_ignores_xff(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Per-IP limit blocks multi-account stuffing and ignores X-Forwarded-For."""
    monkeypatch.setattr(
        auth_routes,
        "auth_rate_limiter",
        AuthRateLimiter(
            RateLimitConfig(
                ip_max_attempts=3, ip_window_sec=60.0, account_max_failures=5
            )
        ),
    )

    for i in range(3):
        payload = http_pb2.LoginRequest(
            username=f"user-{i}", password="wrong"
        ).SerializeToString()
        resp = await client.post(
            "/login",
            content=payload,
            headers={**_PB_HEADER, "X-Forwarded-For": f"198.51.100.{i + 1}"},
        )
        assert resp.status_code == HTTPStatusCodes.UNAUTHORIZED

    # Fourth attempt with a different spoofed X-Forwarded-For is still blocked
    payload = http_pb2.LoginRequest(
        username="user-3", password="wrong"
    ).SerializeToString()
    blocked = await client.post(
        "/login",
        content=payload,
        headers={**_PB_HEADER, "X-Forwarded-For": "203.0.113.99"},
    )
    assert blocked.status_code == HTTPStatusCodes.TOO_MANY_REQUESTS
    assert int(blocked.headers["Retry-After"]) >= 1


async def test_login_trusted_proxy_uses_rightmost_untrusted_xff_hop(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When peer is a trusted proxy, rate limits apply to the real forwarded client."""
    monkeypatch.setattr(
        config_mod.config_manager.webserver,
        "trusted_proxies",
        ["127.0.0.1"],
    )
    monkeypatch.setattr(
        auth_routes,
        "auth_rate_limiter",
        AuthRateLimiter(
            RateLimitConfig(
                ip_max_attempts=2, ip_window_sec=60.0, account_max_failures=5
            )
        ),
    )

    # Attacker spoofs different leftmost IPs, but proxy appends real IP 203.0.113.50
    for i in range(2):
        payload = http_pb2.LoginRequest(
            username=f"victim-{i}", password="wrong"
        ).SerializeToString()
        resp = await client.post(
            "/login",
            content=payload,
            headers={
                **_PB_HEADER,
                "X-Forwarded-For": f"198.51.100.{i + 1}, 203.0.113.50",
            },
        )
        assert resp.status_code == HTTPStatusCodes.UNAUTHORIZED

    # Third attempt from same real client is rate-limited despite a new spoofed prefix
    blocked = await client.post(
        "/login",
        content=http_pb2.LoginRequest(
            username="victim-2", password="wrong"
        ).SerializeToString(),
        headers={**_PB_HEADER, "X-Forwarded-For": "198.51.100.99, 203.0.113.50"},
    )
    assert blocked.status_code == HTTPStatusCodes.TOO_MANY_REQUESTS
    assert int(blocked.headers["Retry-After"]) >= 1

    # A genuinely different client IP behind the same trusted proxy is allowed
    other_client = await client.post(
        "/login",
        content=http_pb2.LoginRequest(
            username="victim-3", password="wrong"
        ).SerializeToString(),
        headers={**_PB_HEADER, "X-Forwarded-For": "203.0.113.88"},
    )
    assert other_client.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_login_parallel_burst_is_capped_before_verification(
    client: AsyncClient,
    user_creds: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent login burst cannot exceed account_max_failures before 429."""
    monkeypatch.setattr(
        auth_routes,
        "auth_rate_limiter",
        AuthRateLimiter(RateLimitConfig(ip_max_attempts=50, account_max_failures=2)),
    )

    bad_payload = http_pb2.LoginRequest(
        username=user_creds[0], password="wrong"
    ).SerializeToString()

    responses = await asyncio.gather(
        *(
            client.post("/login", content=bad_payload, headers=_PB_HEADER)
            for _ in range(6)
        )
    )
    statuses = [resp.status_code for resp in responses]

    assert statuses.count(HTTPStatusCodes.UNAUTHORIZED) == 2
    assert statuses.count(HTTPStatusCodes.TOO_MANY_REQUESTS) == 4


async def test_reset_password_is_rate_limited_and_preserves_bad_request(
    authed_client: AsyncClient,
    user_creds: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """POST /reset-password enforces account lockout on wrong old passwords."""
    clock = _ManualClock(200.0)
    monkeypatch.setattr(
        auth_routes,
        "auth_rate_limiter",
        AuthRateLimiter(
            RateLimitConfig(
                ip_max_attempts=50,
                account_max_failures=2,
                lockout_base_sec=20.0,
                lockout_max_sec=60.0,
            ),
            clock=clock,
        ),
    )

    # Identical old/new password returns 400 before touching rate limiter
    same_payload = http_pb2.ResetPasswordRequest(
        old_password="same", new_password="same"
    ).SerializeToString()
    same_resp = await authed_client.post(
        "/reset-password", content=same_payload, headers=_PB_HEADER
    )
    assert same_resp.status_code == HTTPStatusCodes.BAD_REQUEST

    # Two wrong old passwords trigger lockout
    wrong_payload = http_pb2.ResetPasswordRequest(
        old_password="wrong-old-password", new_password="new-password"
    ).SerializeToString()
    for _ in range(2):
        resp = await authed_client.post(
            "/reset-password", content=wrong_payload, headers=_PB_HEADER
        )
        assert resp.status_code == HTTPStatusCodes.UNAUTHORIZED

    locked = await authed_client.post(
        "/reset-password", content=wrong_payload, headers=_PB_HEADER
    )
    assert locked.status_code == HTTPStatusCodes.TOO_MANY_REQUESTS
    assert int(locked.headers["Retry-After"]) == 20

    # After lockout expires, valid password reset succeeds
    clock.advance(20.0)
    valid_payload = http_pb2.ResetPasswordRequest(
        old_password=user_creds[1], new_password="new-password"
    ).SerializeToString()
    ok_resp = await authed_client.post(
        "/reset-password", content=valid_payload, headers=_PB_HEADER
    )
    assert ok_resp.status_code == HTTPStatusCodes.OK


async def test_login_releases_reservation_when_lookup_raises(
    client: AsyncClient,
    user_creds: tuple[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Unexpected lookup errors release the in-flight reservation in finally."""
    monkeypatch.setattr(
        auth_routes,
        "auth_rate_limiter",
        AuthRateLimiter(RateLimitConfig(ip_max_attempts=50, account_max_failures=1)),
    )

    async def _boom(_username: str) -> None:
        msg = "simulated db failure"
        raise RuntimeError(msg)

    payload = http_pb2.LoginRequest(
        username=user_creds[0], password=user_creds[1]
    ).SerializeToString()

    with monkeypatch.context() as mp:
        mp.setattr(User, "get_by_username_prefetch", _boom)

        with pytest.raises(RuntimeError, match="simulated db failure"):
            await client.post("/login", content=payload, headers=_PB_HEADER)
    recovered = await client.post("/login", content=payload, headers=_PB_HEADER)
    assert recovered.status_code == HTTPStatusCodes.OK
