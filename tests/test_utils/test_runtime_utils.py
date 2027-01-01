"""Tests for crypto, env, asyncio, background, and connection utilities."""

import asyncio
import contextvars
import datetime as dt
import io
import ipaddress
import logging
import os
import stat
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from pulsarity._core.utils.asyncio import (
    compute_pool_worker_count,
    create_compute_executor,
    hash_concurrency_limit,
    run_coroutine_from_thread,
    run_in_compute_pool,
    wait_task_cancellation,
)
from pulsarity._core.utils.background import BackgroundTaskManager
from pulsarity._core.utils.config import _GeneralConfig
from pulsarity._core.utils.connections import WebsocketConnTracker
from pulsarity._core.utils.crypto import (
    cert_needs_renewal,
    ensure_self_signed_certs,
    generate_local_ca,
    generate_server_cert,
    normalize_san_entries,
    resolve_cert_reference_time,
)
from pulsarity._core.utils.env import EnvironmentType, is_raspberry_pi, uv_in_env

if TYPE_CHECKING:
    from collections.abc import Callable


def test_normalize_san_entries_deduplicates_and_includes_loopback() -> None:
    """normalize_san_entries includes loopback defaults and skips unspecified IPs."""
    dns_names, ip_addresses = normalize_san_entries(
        dns_names=["  Pulsarity.Local. ", "LOCALHOST", "", "track.local"],
        ip_addresses=[
            "0.0.0.0",  # noqa: S104
            "::",
            "192.168.1.50",
            "127.0.0.1",
            ipaddress.IPv4Address("192.168.1.50"),
            "fe80::1",
        ],
    )

    assert dns_names == ("localhost", "pulsarity.local", "track.local")
    assert ip_addresses == (
        ipaddress.IPv4Address("127.0.0.1"),
        ipaddress.IPv6Address("::1"),
        ipaddress.IPv4Address("192.168.1.50"),
        ipaddress.IPv6Address("fe80::1"),
    )


def test_generate_local_ca_and_server_cert_constraints_and_permissions(
    tmp_path: Path,
) -> None:
    """Local CA and leaf cert have proper X.509 constraints, SANs, and POSIX perms."""
    now = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC)
    ca_key_file = tmp_path / "certs" / "ca.key"
    ca_cert_file = tmp_path / "certs" / "ca.crt"
    leaf_key_file = tmp_path / "certs" / "server.key"
    leaf_cert_file = tmp_path / "certs" / "server.crt"

    ca_key, ca_cert = generate_local_ca(ca_key_file, ca_cert_file, now=now)
    leaf_cert = generate_server_cert(
        leaf_key_file,
        leaf_cert_file,
        ca_key=ca_key,
        ca_cert=ca_cert,
        dns_names=["pulsarity.local"],
        ip_addresses=["192.168.1.25"],
        now=now,
    )

    loaded_leaf_key = serialization.load_pem_private_key(
        leaf_key_file.read_bytes(), password=None
    )
    assert isinstance(loaded_leaf_key, ec.EllipticCurvePrivateKey)
    assert loaded_leaf_key.public_key() == leaf_cert.public_key()

    ca_bc = ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert ca_bc.ca is True
    assert ca_bc.path_length == 0

    leaf_bc = leaf_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert leaf_bc.ca is False

    leaf_ku = leaf_cert.extensions.get_extension_for_class(x509.KeyUsage).value
    assert leaf_ku.digital_signature is True
    assert leaf_ku.key_cert_sign is False

    leaf_eku = leaf_cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in leaf_eku

    assert (leaf_cert.not_valid_after_utc - now).days == 395
    assert leaf_cert.not_valid_before_utc == now - dt.timedelta(days=1)
    assert (leaf_cert.not_valid_after_utc - leaf_cert.not_valid_before_utc).days <= 398
    assert ca_cert.not_valid_before_utc == now - dt.timedelta(days=365)
    leaf_cert.verify_directly_issued_by(ca_cert)

    san = leaf_cert.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    assert san.get_values_for_type(x509.DNSName) == ["localhost", "pulsarity.local"]
    assert ipaddress.IPv4Address("192.168.1.25") in san.get_values_for_type(
        x509.IPAddress
    )

    if os.name == "posix":
        assert stat.S_IMODE(ca_key_file.stat().st_mode) == 0o600
        assert stat.S_IMODE(leaf_key_file.stat().st_mode) == 0o600


def test_cert_needs_renewal_checks_validity_san_presence_and_mismatch(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """cert_needs_renewal detects expiry and SAN drift without wiping on stale clock."""
    now = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC)
    key = ec.generate_private_key(ec.SECP256R1())
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "NoSAN")])
    no_san_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=395))
        .sign(key, hashes.SHA256())
    )

    assert cert_needs_renewal(no_san_cert, now=now) is True
    assert cert_needs_renewal(no_san_cert, now=now + dt.timedelta(days=380)) is True

    with_san_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=395))
        .add_extension(
            x509.SubjectAlternativeName(
                [
                    x509.DNSName("localhost"),
                    x509.DNSName("pulsarity.local"),
                    x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")),
                    x509.IPAddress(ipaddress.IPv6Address("::1")),
                ]
            ),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )

    assert (
        cert_needs_renewal(
            with_san_cert,
            expected_dns_names=["pulsarity.local"],
            now=now,
        )
        is False
    )

    with caplog.at_level(logging.WARNING):
        assert (
            cert_needs_renewal(
                with_san_cert,
                expected_dns_names=["pulsarity.local"],
                now=now - dt.timedelta(days=10),
            )
            is False
        )
    assert any("stale" in rec.message for rec in caplog.records)
    assert (
        cert_needs_renewal(
            with_san_cert,
            expected_dns_names=["other.local"],
            now=now,
        )
        is True
    )
    assert (
        cert_needs_renewal(
            with_san_cert,
            expected_ip_addresses=["192.168.1.99"],
            now=now,
        )
        is True
    )


def test_ensure_self_signed_certs_lifecycle_and_recovery(tmp_path: Path) -> None:
    """ensure_self_signed_certs reuses valid pairs and recovers from drift."""
    now = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC)
    ca_key = tmp_path / "ca.key"
    ca_cert = tmp_path / "ca.crt"
    leaf_key = tmp_path / "server.key"
    leaf_cert = tmp_path / "server.crt"

    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10"],
            now=now,
        )
        is True
    )

    # Identical inputs reuse existing CA and leaf cert.
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10"],
            now=now,
        )
        is False
    )

    # Backward/stale system clock preserves both existing CA and leaf cert.
    ca_cert_bytes = ca_cert.read_bytes()
    leaf_cert_bytes = leaf_cert.read_bytes()
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10"],
            now=now - dt.timedelta(days=400),
        )
        is False
    )
    assert ca_cert.read_bytes() == ca_cert_bytes
    assert leaf_cert.read_bytes() == leaf_cert_bytes

    # Adding a new LAN IP triggers leaf renewal while preserving CA.
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )
    assert ca_cert.read_bytes() == ca_cert_bytes

    # Mismatched leaf key triggers leaf renewal.
    other_leaf_key = ec.generate_private_key(ec.SECP256R1())
    leaf_key.write_bytes(
        other_leaf_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )

    # Non-EC leaf key triggers leaf renewal.
    rsa_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    leaf_key.write_bytes(
        rsa_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )

    # Corrupt leaf cert triggers leaf renewal.
    leaf_cert.write_bytes(b"not a pem cert")
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )

    # Leaf signed by a different CA triggers leaf renewal.
    other_ca_key = tmp_path / "other_ca.key"
    other_ca_cert = tmp_path / "other_ca.crt"
    o_key, o_cert = generate_local_ca(other_ca_key, other_ca_cert, now=now)
    generate_server_cert(
        leaf_key,
        leaf_cert,
        ca_key=o_key,
        ca_cert=o_cert,
        dns_names=["pulsarity.local"],
        ip_addresses=["192.168.1.10", "192.168.1.11"],
        now=now,
    )
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )

    # Corrupt or expiring CA triggers full CA + leaf regeneration.
    ca_cert.write_bytes(b"corrupt")
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )
    assert ca_cert.read_bytes() != ca_cert_bytes

    # Mismatched CA key/cert triggers CA regeneration.
    ca_key.write_bytes(other_ca_key.read_bytes())
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )

    # Non-EC CA key triggers CA regeneration.
    ca_key.write_bytes(
        rsa_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now,
        )
        is True
    )

    # Expiring CA triggers CA regeneration.
    assert (
        ensure_self_signed_certs(
            ca_key,
            ca_cert,
            leaf_key,
            leaf_cert,
            dns_names=["pulsarity.local"],
            ip_addresses=["192.168.1.10", "192.168.1.11"],
            now=now + dt.timedelta(days=365 * 10),
        )
        is True
    )


@pytest.mark.parametrize(
    ("floor_time", "expected"),
    [
        pytest.param(None, dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC), id="none"),
        pytest.param(
            dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC),
            dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC),
            id="aware-past",
        ),
        pytest.param(
            dt.datetime(2027, 2, 1, 12, 0, tzinfo=dt.UTC),
            dt.datetime(2027, 2, 1, 12, 0, tzinfo=dt.UTC),
            id="aware-future",
        ),
        pytest.param(
            dt.datetime(2026, 12, 1, 12, 0),  # noqa: DTZ001
            dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC),
            id="naive-past",
        ),
        pytest.param(
            dt.datetime(2027, 2, 1, 12, 0),  # noqa: DTZ001
            dt.datetime(2027, 2, 1, 12, 0, tzinfo=dt.UTC),
            id="naive-future",
        ),
    ],
)
def test_resolve_cert_reference_time(
    floor_time: dt.datetime | None,
    expected: dt.datetime,
) -> None:
    """resolve_cert_reference_time clamps lagging clocks up to floor_time in UTC."""
    now = dt.datetime(2027, 1, 1, 12, 0, tzinfo=dt.UTC)
    assert resolve_cert_reference_time(now, floor_time) == expected


@pytest.mark.parametrize(
    ("cpuinfo_content", "expected"),
    [
        pytest.param("Processor\t: ARM\nHardware\t: BCM2711\n", True, id="pi-bcm2711"),
        pytest.param("Hardware\t: BCM2835\n", True, id="pi-bcm2835"),
        pytest.param("Hardware\t: Intel\n", False, id="non-pi-hardware"),
        pytest.param("model name\t: x86_64\n", False, id="no-hardware-line"),
        pytest.param(None, False, id="proc-cpuinfo-unreadable"),
    ],
)
def test_is_raspberry_pi(
    monkeypatch: pytest.MonkeyPatch,
    cpuinfo_content: str | None,
    expected: bool,
) -> None:
    """is_raspberry_pi detects known Raspberry Pi chipsets and handles errors."""
    real_open = Path.open

    def _fake_open(self: Path, *args: object, **kwargs: object) -> object:
        if self == Path("/proc/cpuinfo"):
            if cpuinfo_content is None:
                msg = "no proc"
                raise OSError(msg)
            return io.StringIO(cpuinfo_content)
        return real_open(self, *args, **kwargs)  # ty: ignore[no-matching-overload]

    monkeypatch.setattr(Path, "open", _fake_open)

    assert is_raspberry_pi() is expected


@pytest.mark.parametrize(
    ("runner", "expected"),
    [
        pytest.param(
            lambda *_a, **_kw: subprocess.CompletedProcess(
                args=["uv"], returncode=0, stdout="uv 0.14.0"
            ),
            True,
            id="uv-available",
        ),
        pytest.param(
            lambda *_a, **_kw: subprocess.CompletedProcess(
                args=["uv"], returncode=1, stdout=""
            ),
            False,
            id="uv-nonzero-exit",
        ),
        pytest.param(
            lambda *_a, **_kw: (_ for _ in ()).throw(
                subprocess.TimeoutExpired(cmd="uv", timeout=5)
            ),
            False,
            id="uv-timeout",
        ),
        pytest.param(
            lambda *_a, **_kw: (_ for _ in ()).throw(FileNotFoundError()),
            False,
            id="uv-missing-binary",
        ),
    ],
)
def test_uv_in_env(
    monkeypatch: pytest.MonkeyPatch,
    runner: Callable[..., object],
    expected: bool,
) -> None:
    """uv_in_env reflects subprocess exit code and handles timeout/missing binary."""
    monkeypatch.setattr(subprocess, "run", runner)

    assert uv_in_env() is expected


@pytest.mark.parametrize(
    ("pyapp", "docker", "is_pi", "has_uv"),
    [
        pytest.param("1", "1", True, True, id="all-enabled"),
        pytest.param("0", "0", False, False, id="all-zero-disabled"),
        pytest.param(None, None, False, False, id="env-vars-unset"),
    ],
)
def test_environment_type_flags(
    monkeypatch: pytest.MonkeyPatch,
    pyapp: str | None,
    docker: str | None,
    is_pi: bool,
    has_uv: bool,
) -> None:
    """EnvironmentType.get_env_type reflects env vars, /proc/cpuinfo, and uv."""
    if pyapp is None:
        monkeypatch.delenv("PYAPP", raising=False)
    else:
        monkeypatch.setenv("PYAPP", pyapp)

    if docker is None:
        monkeypatch.delenv("DOCKER", raising=False)
    else:
        monkeypatch.setenv("DOCKER", docker)

    real_open = Path.open

    def _fake_open(self: Path, *args: object, **kwargs: object) -> object:
        if self == Path("/proc/cpuinfo"):
            return io.StringIO("Hardware: BCM2711\n" if is_pi else "Hardware: Other\n")
        return real_open(self, *args, **kwargs)  # ty: ignore[no-matching-overload]

    monkeypatch.setattr(Path, "open", _fake_open)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *_a, **_kw: subprocess.CompletedProcess(
            args=["uv"], returncode=0 if has_uv else 1
        ),
    )

    env = EnvironmentType.get_env_type()

    assert (EnvironmentType.PYAPP in env) is (pyapp == "1")
    assert (EnvironmentType.DOCKER in env) is (docker == "1")
    assert (EnvironmentType.RASP_PI in env) is is_pi
    assert (EnvironmentType.UV in env) is has_uv


@pytest.mark.parametrize(
    ("cpu_count", "max_workers", "gil_enabled", "expected"),
    [
        pytest.param(1, -1, False, 1, id="1-core-freethreaded"),
        pytest.param(2, -1, False, 1, id="2-core-freethreaded-reserves-loop"),
        pytest.param(4, -1, False, 3, id="4-core-pi-freethreaded"),
        pytest.param(8, -1, False, 7, id="8-core-freethreaded"),
        pytest.param(16, -1, False, 15, id="16-core-freethreaded"),
        pytest.param(4, -1, True, 3, id="4-core-pi-gil"),
        pytest.param(8, -1, True, 4, id="8-core-gil-capped-at-4"),
        pytest.param(16, -1, True, 4, id="16-core-gil-capped-at-4"),
        pytest.param(16, 2, True, 2, id="16-core-gil-cap-2"),
        pytest.param(4, 2, False, 2, id="4-core-cap-2"),
        pytest.param(4, 10, False, 3, id="4-core-cap-clamped-to-available"),
        pytest.param(16, 4, False, 4, id="16-core-cap-4"),
    ],
)
def test_compute_pool_worker_count_scaling(
    cpu_count: int,
    max_workers: int,
    gil_enabled: bool,
    expected: int,
) -> None:
    """compute_pool_worker_count reserves an event-loop core and applies caps."""
    assert (
        compute_pool_worker_count(
            cpu_count,
            max_workers=max_workers,
            gil_enabled=gil_enabled,
        )
        == expected
    )


def test_compute_pool_worker_count_uses_os_cpu_count(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """compute_pool_worker_count falls back to os.cpu_count() and _is_gil_enabled()."""
    monkeypatch.setattr(os, "cpu_count", lambda: 6)
    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: False)
    assert compute_pool_worker_count() == 5

    monkeypatch.setattr(sys, "_is_gil_enabled", lambda: True)
    assert compute_pool_worker_count() == 4

    monkeypatch.setattr(os, "cpu_count", lambda: None)
    assert compute_pool_worker_count() == 1


@pytest.mark.parametrize(
    "bad_max_workers",
    [
        pytest.param(0, id="zero"),
        pytest.param(-2, id="below-minus-one"),
    ],
)
def test_compute_pool_worker_count_rejects_invalid_ints(bad_max_workers: int) -> None:
    """compute_pool_worker_count rejects 0 and values below -1."""
    with pytest.raises(ValueError, match="max_workers must be -1"):
        compute_pool_worker_count(4, max_workers=bad_max_workers)


@pytest.mark.parametrize(
    "bad_max_workers",
    [
        pytest.param(True, id="bool"),
        pytest.param("4", id="str"),
    ],
)
def test_compute_pool_worker_count_rejects_non_int(bad_max_workers: object) -> None:
    """compute_pool_worker_count rejects bool and non-integer values."""
    with pytest.raises(TypeError, match="max_workers must be an integer"):
        compute_pool_worker_count(4, max_workers=bad_max_workers)  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    ("cpu_count", "max_workers", "gil_enabled", "expected"),
    [
        pytest.param(1, -1, False, 1, id="1-core"),
        pytest.param(2, -1, False, 1, id="2-core"),
        pytest.param(4, -1, False, 2, id="4-core-pi"),
        pytest.param(8, -1, False, 4, id="8-core"),
        pytest.param(16, -1, False, 8, id="16-core-capped-at-8"),
        pytest.param(64, -1, False, 8, id="64-core-capped-at-8"),
        pytest.param(16, -1, True, 3, id="16-core-gil-capped-to-workers-minus-1"),
        pytest.param(16, 3, False, 2, id="16-core-capped-by-max-workers"),
    ],
)
def test_hash_concurrency_limit_scaling(
    cpu_count: int,
    max_workers: int,
    gil_enabled: bool,
    expected: int,
) -> None:
    """hash_concurrency_limit bounds Argon2 concurrency and leaves compute headroom."""
    assert (
        hash_concurrency_limit(
            cpu_count,
            max_workers=max_workers,
            gil_enabled=gil_enabled,
        )
        == expected
    )


def test_create_compute_executor_uses_override() -> None:
    """create_compute_executor creates a named bounded pool."""
    executor = create_compute_executor(max_workers=1)
    try:
        assert executor._max_workers == 1
        assert executor._thread_name_prefix == "pulsarity-compute"
    finally:
        executor.shutdown(wait=True)


def test_general_config_max_compute_workers_validation() -> None:
    """_GeneralConfig validates max_compute_workers."""
    assert _GeneralConfig().max_compute_workers == -1
    assert _GeneralConfig(max_compute_workers=4).max_compute_workers == 4

    with pytest.raises(ValueError, match="max_compute_workers must be -1"):
        _GeneralConfig(max_compute_workers=0)

    with pytest.raises(ValueError, match="max_compute_workers must be -1"):
        _GeneralConfig(max_compute_workers=-2)

    with pytest.raises(TypeError, match="max_compute_workers must be an integer"):
        _GeneralConfig(max_compute_workers=True)


async def test_run_in_compute_pool_executes_off_loop_with_kwargs_and_context() -> None:
    """run_in_compute_pool forwards kwargs, ContextVars, and runs off-loop."""
    sample_var: contextvars.ContextVar[str] = contextvars.ContextVar("sample_var")
    token = sample_var.set("ctx-ok")
    loop_thread = threading.get_ident()

    def _compute(a: int, *, b: int) -> tuple[int, str, int]:
        return (a + b, sample_var.get(), threading.get_ident())

    try:
        total, ctx_val, worker_thread = await run_in_compute_pool(_compute, 2, b=3)
    finally:
        sample_var.reset(token)

    assert total == 5
    assert ctx_val == "ctx-ok"
    assert worker_thread != loop_thread


async def test_run_in_compute_pool_rejects_coroutine_function() -> None:
    """run_in_compute_pool raises TypeError if given an async coroutine function."""

    async def _async_fn() -> int:
        return 1

    async_callable: Any = _async_fn
    with pytest.raises(TypeError, match="requires a synchronous callable"):
        await run_in_compute_pool(async_callable)


async def test_run_coroutine_from_thread() -> None:
    """run_coroutine_from_thread schedules work on the running event loop."""

    async def _compute() -> int:
        return 42

    result_box: list[int] = []

    def _worker() -> None:
        fut = run_coroutine_from_thread(_compute())
        result_box.append(fut.result(timeout=2.0))

    thread = threading.Thread(target=_worker)
    thread.start()
    await asyncio.to_thread(thread.join)

    assert result_box == [42]


async def test_wait_task_cancellation_empty_is_noop() -> None:
    """wait_task_cancellation returns immediately when given no tasks."""
    await wait_task_cancellation([], "should not log", timeout=0.1)


async def test_wait_task_cancellation_empty_generator_is_noop() -> None:
    """wait_task_cancellation handles non-Sized empty iterables safely."""
    empty_gen = (task for task in ())
    await wait_task_cancellation(empty_gen, "should not log", timeout=0.1)


async def test_wait_task_cancellation_logs_done_task_exception(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """wait_task_cancellation logs exceptions from tasks that fail before timeout."""

    async def _fail() -> None:
        msg = "boom"
        raise ValueError(msg)

    failing_task = asyncio.create_task(_fail())

    with caplog.at_level(logging.ERROR):
        await wait_task_cancellation([failing_task], "done task error", timeout=1.0)

    assert "done task error" in caplog.text


async def test_wait_task_cancellation_cancels_hanging_task_after_timeout() -> None:
    """wait_task_cancellation cancels tasks that do not finish before timeout."""
    started = asyncio.Event()
    never_done = asyncio.Event()

    async def _hang() -> None:
        started.set()
        await never_done.wait()

    hanging_task = asyncio.create_task(_hang())
    await started.wait()

    await wait_task_cancellation([hanging_task], "task error", timeout=0.01)

    assert hanging_task.cancelled()


async def test_wait_task_cancellation_logs_cleanup_error(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """wait_task_cancellation logs exceptions raised during cancellation cleanup."""
    started = asyncio.Event()
    never_done = asyncio.Event()

    async def _fail_on_cancel() -> None:
        started.set()
        try:
            await never_done.wait()
        except asyncio.CancelledError as ex:
            msg = "cleanup failure"
            raise RuntimeError(msg) from ex

    failing_task = asyncio.create_task(_fail_on_cancel())
    await started.wait()

    with caplog.at_level(logging.ERROR):
        await wait_task_cancellation([failing_task], "task error", timeout=0.01)

    assert failing_task.done()
    assert isinstance(failing_task.exception(), RuntimeError)
    assert "task error" in caplog.text


async def test_background_add_pregenerated_task_and_shutdown() -> None:
    """add_pregenerated_task tracks external tasks through shutdown."""
    manager = BackgroundTaskManager()
    done = asyncio.Event()

    async def _quick() -> None:
        done.set()

    task = asyncio.create_task(_quick())
    manager.add_pregenerated_task(task)
    await manager.shutdown(2.0)

    assert done.is_set()


async def test_background_add_background_task_cancels_pending_on_shutdown() -> None:
    """add_background_task cancels long-running tasks on shutdown."""
    manager = BackgroundTaskManager()
    started = asyncio.Event()
    never_done = asyncio.Event()

    async def _pending() -> None:
        started.set()
        await never_done.wait()

    task = manager.add_background_task(_pending)
    await started.wait()

    await manager.shutdown(0.01)

    assert task.cancelled()


async def test_background_add_background_task_logs_exception_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """add_background_task logs unhandled exceptions once without duplicate logs."""
    manager = BackgroundTaskManager()
    done_ran = asyncio.Event()

    async def _fail() -> None:
        msg = "bg failure"
        raise RuntimeError(msg)

    with caplog.at_level(logging.ERROR):
        task = manager.add_background_task(_fail)
        task.add_done_callback(lambda _: done_ran.set())
        await done_ran.wait()
        await manager.shutdown(0.1)

    assert caplog.text.count("Error encountered in background task") == 1


async def test_background_add_background_task_supports_non_coroutine_awaitable() -> (
    None
):
    """add_background_task wraps non-coroutine awaitables such as Futures."""
    manager = BackgroundTaskManager()
    loop = asyncio.get_running_loop()
    fut = loop.create_future()

    def _return_future() -> asyncio.Future[Any]:
        return fut

    task = manager.add_background_task(_return_future)
    fut.set_result(99)

    assert await task == 99


async def test_background_add_pregenerated_task_already_done_logs_and_skips(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Already-completed pregenerated tasks log any error and are not tracked."""
    manager = BackgroundTaskManager()

    async def _fail() -> None:
        msg = "already failed"
        raise ValueError(msg)

    done_fail = asyncio.create_task(_fail())
    with pytest.raises(ValueError, match="already failed"):
        await done_fail

    with caplog.at_level(logging.ERROR):
        manager.add_pregenerated_task(done_fail)

    assert done_fail not in manager._tasks
    assert caplog.text.count("Error encountered in background task") == 1


async def test_background_add_tasks_after_shutdown_raises_runtime_error() -> None:
    """Scheduling or registering tasks after shutdown raises RuntimeError."""
    manager = BackgroundTaskManager()
    await manager.shutdown(0.1)
    # Second shutdown is a clean no-op
    await manager.shutdown(0.1)

    called = False

    async def _noop() -> None:
        nonlocal called
        called = True

    with pytest.raises(RuntimeError, match="shutting down"):
        manager.add_background_task(_noop)
    assert called is False

    never = asyncio.Event()

    async def _pending() -> None:
        await never.wait()

    pending_task = asyncio.create_task(_pending())
    with pytest.raises(RuntimeError, match="shutting down"):
        manager.add_pregenerated_task(pending_task)

    await asyncio.gather(pending_task, return_exceptions=True)
    assert pending_task.cancelled()

    done_task = asyncio.create_task(_noop())
    await done_task
    with pytest.raises(RuntimeError, match="shutting down"):
        manager.add_pregenerated_task(done_task)


async def test_background_spawn_during_shutdown_is_rejected(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Tasks attempting to spawn follow-up tasks during shutdown fail cleanly."""
    manager = BackgroundTaskManager()
    started = asyncio.Event()
    never = asyncio.Event()

    async def _child() -> None:
        pass

    async def _parent() -> None:
        started.set()
        try:
            await never.wait()
        finally:
            manager.add_background_task(_child)

    manager.add_background_task(_parent)
    await started.wait()

    with caplog.at_level(logging.ERROR):
        await manager.shutdown(0.01)

    assert "Error encountered in background task" in caplog.text
    assert not manager._tasks


def test_background_off_loop_raises_runtime_error() -> None:
    """add_background_task and add_pregenerated_task require a running event loop."""
    manager = BackgroundTaskManager()

    async def _noop() -> None:
        pass

    with pytest.raises(RuntimeError, match="no running event loop"):
        manager.add_background_task(_noop)

    fake_task: Any = object()
    with pytest.raises(RuntimeError, match="no running event loop"):
        manager.add_pregenerated_task(fake_task)


async def test_websocket_conn_tracker_tracks_nested_connections_and_unwinds() -> None:
    """WebsocketConnTracker blocks wait_all_closed until all nested contexts exit."""
    tracker = WebsocketConnTracker()
    await asyncio.wait_for(tracker.wait_all_closed(), timeout=0.5)

    with tracker:
        with tracker, pytest.raises(TimeoutError):
            await asyncio.wait_for(tracker.wait_all_closed(), timeout=0.01)

        # Still one active connection after inner context exits
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(tracker.wait_all_closed(), timeout=0.01)

    await asyncio.wait_for(tracker.wait_all_closed(), timeout=0.5)

    # Exception inside context still decrements connection count
    def _raise_in_tracker() -> None:
        with tracker:
            msg = "boom"
            raise RuntimeError(msg)

    with pytest.raises(RuntimeError, match="boom"):
        _raise_in_tracker()

    await asyncio.wait_for(tracker.wait_all_closed(), timeout=0.5)
