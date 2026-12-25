"""Tests for configuration serialization, file I/O, and logging configuration."""

import datetime as dt
import json
import logging
import queue
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from pulsarity._core.utils.config import (
    PulsarityConfig,
    _GeneralConfig,
    _parse_types,
    _WebserverConfig,
    generate_logging_config,
    get_sqlite_config,
)
from pulsarity._core.utils.logging import AutoQueueListener, generate_default_config

if TYPE_CHECKING:
    from typing import Any


def test_parse_types_converts_paths_datetimes_and_strips_private_keys() -> None:
    """Verify _parse_types drops private keys and serializes Path and datetime."""
    timestamp = dt.datetime(2026, 1, 2, 3, 4, 5, tzinfo=dt.UTC)
    sample_path = Path("certs") / "test.pem"
    result = _parse_types(
        [
            ("_private", "skip"),
            ("path", sample_path),
            ("when", timestamp),
            ("port", 5000),
        ]
    )

    assert result == {
        "path": str(sample_path),
        "when": "2026-01-02T03:04:05+00:00",
        "port": 5000,
    }


@pytest.mark.parametrize(
    ("key_file", "cert_file", "expected_ssl"),
    [
        pytest.param(None, None, False, id="no-ssl-files"),
        pytest.param("key.pem", None, False, id="only-key-file"),
        pytest.param(None, "cert.pem", False, id="only-cert-file"),
        pytest.param("key.pem", "cert.pem", True, id="both-ssl-files"),
    ],
)
def test_webserver_config_ssl_and_path_coercion(
    key_file: str | None, cert_file: str | None, expected_ssl: bool
) -> None:
    """Verify _WebserverConfig converts path inputs and computes using_ssl."""
    cfg = _WebserverConfig(
        key_file=key_file,  # ty: ignore[invalid-argument-type]
        cert_file=cert_file,  # ty: ignore[invalid-argument-type]
        ca_cert_file="ca.pem",  # ty: ignore[invalid-argument-type]
    )

    assert cfg.using_ssl is expected_ssl
    assert cfg.ca_cert_file == Path("ca.pem")


def test_general_config_parses_iso_datetime_string() -> None:
    """Verify _GeneralConfig converts ISO datetime strings into datetime instances."""
    iso = "2026-06-15T12:30:00+00:00"
    cfg = _GeneralConfig(last_modified_time=iso)  # ty: ignore[invalid-argument-type]
    assert cfg.last_modified_time == dt.datetime.fromisoformat(iso)


def test_pulsarity_config_from_dicts() -> None:
    """Verify PulsarityConfig coerces nested dict sections in __post_init__."""
    raw: dict[str, Any] = {
        "secrets": {"default_username": "ops"},
        "webserver": {"port": 8080},
        "general": {"server_name": "TrackA", "debug": True},
    }
    cfg = PulsarityConfig(**raw)

    assert cfg.secrets.default_username == "ops"
    assert cfg.webserver.port == 8080
    assert cfg.general.server_name == "TrackA"
    assert cfg.general.debug is True


def test_pulsarity_config_roundtrip_and_error_fallbacks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify sync write, from_file load, invalid fallback, and missing file."""
    cfg_path = tmp_path / "config.json"
    original = PulsarityConfig()
    original.general.server_name = "SavedServer"
    original.write_config_to_file(cfg_path)

    loaded = PulsarityConfig.from_file(cfg_path)
    assert loaded.from_save is True
    assert loaded.general.server_name == "SavedServer"

    # Invalid JSON schema triggers TypeError fallback to defaults
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"unknown_section": 123}), encoding="utf-8")
    fallback = PulsarityConfig.from_file(bad_path)
    assert fallback.from_save is False

    # Missing file creates default config file
    missing_path = tmp_path / "missing.json"
    default_out = tmp_path / "default_out.json"
    monkeypatch.setattr("pulsarity._core.utils.config.DEFAULT_CONFIG_FILE", default_out)

    def _write_stub(_self: PulsarityConfig, _filepath: Path = default_out) -> None:
        default_out.write_text("{}", encoding="utf-8")

    monkeypatch.setattr(PulsarityConfig, "write_config_to_file", _write_stub)
    created = PulsarityConfig.from_file(missing_path)
    assert created.from_save is False
    assert default_out.exists()


async def test_pulsarity_config_write_async(tmp_path: Path) -> None:
    """Verify write_config_to_file_async writes valid JSON config."""
    cfg_path = tmp_path / "async_config.json"
    cfg = PulsarityConfig()
    cfg.general.server_name = "AsyncServer"

    await cfg.write_config_to_file_async(cfg_path)

    loaded = PulsarityConfig.from_file(cfg_path)
    assert loaded.general.server_name == "AsyncServer"


def test_get_sqlite_config_and_generate_logging_config() -> None:
    """Verify SQLite config structure and debug/info logging config generation."""
    db_cfg = get_sqlite_config()
    assert set(db_cfg.keys()) == {"system_db", "event_db"}
    assert db_cfg["system_db"]["credentials"]["file_path"] == "system.db"
    assert db_cfg["event_db"]["credentials"]["file_path"] == "event.db"

    debug_cfg = generate_logging_config(debug=True)
    info_cfg = generate_logging_config(debug=False)
    assert debug_cfg["loggers"]["pulsarity"]["level"] == "DEBUG"
    assert info_cfg["loggers"]["pulsarity"]["level"] == "INFO"
    assert generate_default_config("DEBUG") == debug_cfg


def test_auto_queue_listener_starts_and_stops() -> None:
    """Verify AutoQueueListener starts on init and can be stopped cleanly."""
    log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
    handler = logging.NullHandler()
    listener = AutoQueueListener(log_queue, handler)
    try:
        assert listener._thread is not None
        assert listener._thread.is_alive()
    finally:
        listener.stop()
