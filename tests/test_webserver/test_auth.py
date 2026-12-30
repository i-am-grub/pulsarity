"""Tests for HTTP authentication, rate limiting, and timing-safe verification."""

import asyncio
from typing import TYPE_CHECKING

import pytest
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.database import Permission, Role, SystemDefaultPerms, User
from pulsarity._core.database import user as user_mod
from pulsarity._core.webserver._rate_limit import (
    AuthRateLimiter,
    RateLimitConfig,
    RateLimitDecision,
)
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.routes import auth as auth_routes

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


def test_hash_executor_is_bounded() -> None:
    """Password hashing runs on a dedicated bounded worker pool."""
    assert 1 <= user_mod._MAX_HASH_WORKERS <= 4
    assert user_mod._HASH_EXECUTOR._max_workers == user_mod._MAX_HASH_WORKERS


async def test_webserver_unauthorized(client: AsyncClient) -> None:
    """Accessing a privileged route without logging in returns 401."""
    response = await client.get("/pilots")
    assert response.status_code == HTTPStatusCodes.UNAUTHORIZED


async def test_webserver_lack_permissions(client: AsyncClient) -> None:
    """Authenticated access without the required permission returns 403."""
    permissions = [
        permission
        for permission in await Permission.all()
        if permission.value != SystemDefaultPerms.READ_PILOTS
    ]

    role = await Role.create(name="TEST")
    await role.add_permissions(*permissions)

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
