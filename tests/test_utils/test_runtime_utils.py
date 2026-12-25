"""Tests for crypto, env, asyncio, background, and connection utilities."""

import asyncio
import subprocess
import threading
from typing import TYPE_CHECKING

from cryptography import x509
from cryptography.hazmat.primitives import serialization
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
    from pathlib import Path

    import pytest


def test_generate_self_signed_cert_creates_valid_pem_pair(tmp_path: Path) -> None:
    """Verify generate_self_signed_cert writes a valid EC key and X.509 cert."""
    key_file = tmp_path / "server.key"
    cert_file = tmp_path / "server.crt"

    generate_self_signed_cert(key_file, cert_file)

    key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    cert = x509.load_pem_x509_certificate(cert_file.read_bytes())

    assert key is not None
    cn = cert.subject.get_attributes_for_oid(x509.oid.NameOID.COMMON_NAME)[0].value
    assert cn == "Pulsarity Webserver"


def test_is_raspberry_pi_reads_proc_cpuinfo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify is_raspberry_pi handles OSError gracefully."""

    def _raise_oserror(_self: Path, *_args: object, **_kwargs: object) -> object:
        msg = "no proc"
        raise OSError(msg)

    monkeypatch.setattr("pathlib.Path.open", _raise_oserror)
    assert is_raspberry_pi() is False


def test_uv_in_env_handles_timeout_and_missing_binary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify uv_in_env returns False on FileNotFoundError or TimeoutExpired."""

    def _raise_timeout(*_args: object, **_kwargs: object) -> object:
        raise subprocess.TimeoutExpired(cmd="uv", timeout=5)

    monkeypatch.setattr(subprocess, "run", _raise_timeout)
    assert uv_in_env() is False

    def _raise_not_found(*_args: object, **_kwargs: object) -> object:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", _raise_not_found)
    assert uv_in_env() is False


def test_environment_type_flags_from_env_vars(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify EnvironmentType.get_env_type reflects PYAPP, DOCKER, and helper flags."""
    monkeypatch.setenv("PYAPP", "1")
    monkeypatch.setenv("DOCKER", "1")
    monkeypatch.setattr("pulsarity._core.utils.env.is_raspberry_pi", lambda: True)
    monkeypatch.setattr("pulsarity._core.utils.env.uv_in_env", lambda: True)

    env = EnvironmentType.get_env_type()
    assert EnvironmentType.PYAPP in env
    assert EnvironmentType.DOCKER in env
    assert EnvironmentType.RASP_PI in env
    assert EnvironmentType.UV in env


async def test_ensure_async_supports_sync_and_async_callables() -> None:
    """Verify ensure_async runs both sync functions (in executor) and coroutines."""

    def sync_add(a: int, b: int) -> int:
        return a + b

    async def async_add(a: int, b: int) -> int:
        return a + b

    assert await ensure_async(sync_add, 2, 3) == 5
    assert await ensure_async(async_add, 4, 5) == 9


async def test_run_coroutine_from_thread() -> None:
    """Verify run_coroutine_from_thread schedules work on the running event loop."""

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


async def test_wait_task_cancellation_empty_timeout_and_error_handling() -> None:
    """Verify wait_task_cancellation handles empty sets, timeouts, and errors."""
    await wait_task_cancellation([], "should not log", timeout=0.1)

    never_done = asyncio.Event()

    async def _hang() -> None:
        await never_done.wait()

    async def _fail_on_cancel() -> None:
        try:
            await never_done.wait()
        except asyncio.CancelledError as ex:
            msg = "cleanup failure"
            raise RuntimeError(msg) from ex

    hanging_task = asyncio.create_task(_hang())
    failing_task = asyncio.create_task(_fail_on_cancel())
    await asyncio.sleep(0)

    await wait_task_cancellation(
        [hanging_task, failing_task], "task error", timeout=0.01
    )
    assert hanging_task.cancelled()
    assert failing_task.done()


async def test_background_add_pregenerated_task_and_shutdown() -> None:
    """Verify add_pregenerated_task tracks external tasks through shutdown."""
    done = asyncio.Event()

    async def _quick() -> None:
        done.set()

    task = asyncio.create_task(_quick())
    background.add_pregenerated_task(task)
    await background.shutdown(2.0)

    assert done.is_set()


async def test_websocket_conn_tracker_wait_all_closed() -> None:
    """Verify WebsocketConnTracker blocks wait_all_closed until all contexts exit."""
    tracker = WebsocketConnTracker()
    await asyncio.wait_for(tracker.wait_all_closed(), timeout=0.5)

    with tracker:
        waiter = asyncio.create_task(tracker.wait_all_closed())
        await asyncio.sleep(0)
        assert not waiter.done()

    await asyncio.wait_for(waiter, timeout=0.5)
    assert waiter.done()
