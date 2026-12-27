"""Tests for crypto, env, asyncio, background, and connection utilities."""

import asyncio
import io
import logging
import subprocess
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from pulsarity._core.utils import background
from pulsarity._core.utils.asyncio import (
    ensure_async,
    run_coroutine_from_thread,
    wait_task_cancellation,
)
from pulsarity._core.utils.connections import WebsocketConnTracker
from pulsarity._core.utils.crypto import generate_self_signed_cert
from pulsarity._core.utils.env import EnvironmentType, is_raspberry_pi, uv_in_env

if TYPE_CHECKING:
    from collections.abc import Callable


def test_generate_self_signed_cert_creates_matching_ec_pem_pair(
    tmp_path: Path,
) -> None:
    """generate_self_signed_cert writes a matching EC key and self-signed cert."""
    key_file = tmp_path / "server.key"
    cert_file = tmp_path / "server.crt"

    generate_self_signed_cert(key_file, cert_file)

    key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    cert = x509.load_pem_x509_certificate(cert_file.read_bytes())

    assert isinstance(key, ec.EllipticCurvePrivateKey)
    assert key.public_key() == cert.public_key()
    assert cert.issuer == cert.subject
    cn = cert.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
    assert cn == "Pulsarity Webserver"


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


async def test_ensure_async_supports_sync_and_async_callables() -> None:
    """ensure_async runs both sync functions (in executor) and coroutines."""

    def sync_add(a: int, b: int) -> int:
        return a + b

    async def async_add(a: int, b: int) -> int:
        return a + b

    assert await ensure_async(sync_add, 2, 3) == 5
    assert await ensure_async(async_add, 4, 5) == 9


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
    done = asyncio.Event()

    async def _quick() -> None:
        done.set()

    task = asyncio.create_task(_quick())
    background.add_pregenerated_task(task)
    await background.shutdown(2.0)

    assert done.is_set()


async def test_background_add_background_task_cancels_pending_on_shutdown() -> None:
    """add_background_task cancels long-running tasks on shutdown."""
    started = asyncio.Event()
    never_done = asyncio.Event()

    async def _pending() -> None:
        started.set()
        await never_done.wait()

    task = background.add_background_task(_pending)
    await started.wait()

    await background.shutdown(0.01)

    assert task.cancelled()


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
