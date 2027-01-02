"""Tests for configuration serialization, file I/O, and logging configuration."""

import datetime as dt
import ipaddress
import json
import logging
import queue
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Literal, override

import pytest
from pulsarity._core.utils.config import (
    PulsarityConfig,
    generate_logging_config,
    get_sqlite_config,
    sanitize_mdns_hostname,
)
from pulsarity._core.utils.logging import AutoQueueListener, generate_default_config

if TYPE_CHECKING:
    from typing import Any


@pytest.mark.parametrize(
    ("key_file", "cert_file", "expected_ssl"),
    [
        pytest.param(None, None, False, id="no-ssl-files"),
        pytest.param("key.pem", None, False, id="only-key-file"),
        pytest.param(None, "cert.pem", False, id="only-cert-file"),
        pytest.param("key.pem", "cert.pem", True, id="both-ssl-files"),
    ],
)
def test_pulsarity_config_ssl_and_path_coercion(
    key_file: str | None, cert_file: str | None, expected_ssl: bool
) -> None:
    """PulsarityConfig coerces webserver path strings and computes using_ssl."""
    raw: dict[str, Any] = {
        "webserver": {
            "key_file": key_file,
            "cert_file": cert_file,
            "ca_cert_file": "ca.pem",
        }
    }

    cfg = PulsarityConfig(**raw)

    assert cfg.webserver.using_ssl is expected_ssl
    assert cfg.webserver.ca_cert_file == Path("ca.pem")


def test_pulsarity_config_mdns_and_self_signed_cert_defaults(tmp_path: Path) -> None:
    """PulsarityConfig handles mdns settings, self_signed_certs, and cert paths."""
    raw: dict[str, Any] = {
        "webserver": {
            "self_signed_certs": True,
            "ca_key_file": "custom/ca.key",
        },
        "mdns": {
            "enabled": True,
            "hostname": "Track Timer 1.local.",
            "advertise": False,
        },
    }
    cfg = PulsarityConfig(**raw)

    assert cfg.webserver.using_ssl is True
    assert cfg.webserver.resolved_cert_paths() == (
        Path("custom/ca.key"),
        Path("certs/ca.crt"),
        Path("certs/server.key"),
        Path("certs/server.crt"),
    )
    assert cfg.mdns.enabled is True
    assert cfg.mdns.advertise is False
    assert cfg.mdns_hostname == "track-timer-1"

    cfg_path = tmp_path / "config.json"
    cfg.write_config_to_file(cfg_path)
    reloaded = PulsarityConfig.from_file(cfg_path)
    assert reloaded.webserver.self_signed_certs is True
    assert reloaded.webserver.ca_key_file == Path("custom/ca.key")
    assert reloaded.mdns.advertise is False
    assert reloaded.mdns_hostname == "track-timer-1"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("Pulsarity", "pulsarity", id="simple"),
        pytest.param("Track_01.local.", "track-01", id="strip-local-dot"),
        pytest.param("My Node.LOCAL", "my-node", id="strip-local-upper"),
        pytest.param("!!!", "pulsarity", id="fallback"),
        pytest.param("a" * 80, "a" * 63, id="truncate-63"),
    ],
)
def test_sanitize_mdns_hostname(raw: str, expected: str) -> None:
    """sanitize_mdns_hostname normalizes arbitrary names into valid mDNS labels."""
    assert sanitize_mdns_hostname(raw) == expected


@pytest.mark.parametrize(
    ("kwargs", "exc_type"),
    [
        pytest.param(
            {"webserver": {"self_signed_certs": "yes"}}, TypeError, id="ssl-type"
        ),
        pytest.param({"mdns": {"enabled": "yes"}}, TypeError, id="mdns-enabled-type"),
        pytest.param({"mdns": {"advertise": 1}}, TypeError, id="mdns-advertise-type"),
        pytest.param({"mdns": {"hostname": 123}}, TypeError, id="mdns-host-type"),
        pytest.param({"mdns": {"hostname": "   "}}, ValueError, id="mdns-host-empty"),
    ],
)
def test_pulsarity_config_mdns_and_ssl_validation_errors(
    kwargs: dict[str, Any], exc_type: type[Exception]
) -> None:
    """Invalid mdns or self_signed_certs config fields raise TypeError/ValueError."""
    with pytest.raises(exc_type):
        PulsarityConfig(**kwargs)


def test_pulsarity_config_coerces_nested_dicts_and_iso_datetime() -> None:
    """PulsarityConfig coerces nested dict sections and ISO datetime strings."""
    iso = "2026-06-15T12:30:00+00:00"
    raw: dict[str, Any] = {
        "secrets": {"default_username": "ops"},
        "webserver": {"port": 8080},
        "general": {
            "server_name": "TrackA",
            "debug": True,
            "last_modified_time": iso,
        },
    }

    cfg = PulsarityConfig(**raw)

    assert cfg.secrets.default_username == "ops"
    assert cfg.webserver.port == 8080
    assert cfg.general.server_name == "TrackA"
    assert cfg.general.debug is True
    assert cfg.general.last_modified_time == dt.datetime.fromisoformat(iso)


def test_pulsarity_config_roundtrip_serializes_paths_and_strips_private_fields(
    tmp_path: Path,
) -> None:
    """Write/reload preserves paths and datetimes while omitting private keys."""
    cfg_path = tmp_path / "config.json"
    original = PulsarityConfig()
    original.general.server_name = "SavedServer"
    original.webserver.key_file = Path("certs") / "server.key"
    original.webserver.cert_file = Path("certs") / "server.crt"

    original.write_config_to_file(cfg_path)
    raw_json = json.loads(cfg_path.read_text(encoding="utf-8"))
    loaded = PulsarityConfig.from_file(cfg_path)

    assert "_lock" not in raw_json
    assert "_from_save" not in raw_json
    assert loaded.from_save is True
    assert loaded.general.server_name == "SavedServer"
    assert loaded.webserver.key_file == Path("certs") / "server.key"
    assert loaded.webserver.cert_file == Path("certs") / "server.crt"
    assert loaded.webserver.using_ssl is True
    assert isinstance(loaded.general.last_modified_time, dt.datetime)


def test_pulsarity_config_from_file_invalid_schema_falls_back_to_defaults(
    tmp_path: Path,
) -> None:
    """Invalid JSON schema triggers TypeError fallback to default config."""
    bad_path = tmp_path / "bad.json"
    bad_path.write_text(json.dumps({"unknown_section": 123}), encoding="utf-8")

    loaded = PulsarityConfig.from_file(bad_path)

    assert loaded.from_save is False


def test_pulsarity_config_from_file_missing_creates_default_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing config file returns defaults and writes default config.json."""
    monkeypatch.chdir(tmp_path)
    missing_path = tmp_path / "missing.json"

    loaded = PulsarityConfig.from_file(missing_path)

    assert loaded.from_save is False
    default_file = tmp_path / "config.json"
    assert default_file.exists()
    reloaded = PulsarityConfig.from_file(default_file)
    assert reloaded.from_save is True


async def test_pulsarity_config_write_async(tmp_path: Path) -> None:
    """write_config_to_file_async writes a valid JSON config file."""
    cfg_path = tmp_path / "async_config.json"
    cfg = PulsarityConfig()
    cfg.general.server_name = "AsyncServer"

    await cfg.write_config_to_file_async(cfg_path)
    loaded = PulsarityConfig.from_file(cfg_path)

    assert loaded.from_save is True
    assert loaded.general.server_name == "AsyncServer"


def test_pulsarity_config_trusted_proxies_parsing_and_roundtrip(
    tmp_path: Path,
) -> None:
    """trusted_proxies validates IP/CIDR entries, normalizes IPv4-mapped, and saves."""
    cfg_path = tmp_path / "proxy_config.json"
    cfg = PulsarityConfig(
        webserver={  # ty: ignore[invalid-argument-type]
            "trusted_proxies": [
                "127.0.0.1",
                "10.0.0.0/8",
                "::1",
                "::ffff:192.168.1.0/120",
            ]
        }
    )

    assert cfg.webserver.trusted_proxy_networks == (
        ipaddress.IPv4Network("127.0.0.1/32"),
        ipaddress.IPv4Network("10.0.0.0/8"),
        ipaddress.IPv6Network("::1/128"),
        ipaddress.IPv4Network("192.168.1.0/24"),
    )

    cfg.write_config_to_file(cfg_path)
    reloaded = PulsarityConfig.from_file(cfg_path)
    assert reloaded.webserver.trusted_proxies == [
        "127.0.0.1",
        "10.0.0.0/8",
        "::1",
        "::ffff:192.168.1.0/120",
    ]
    assert reloaded.webserver.trusted_proxy_networks == (
        cfg.webserver.trusted_proxy_networks
    )


@pytest.mark.parametrize(
    ("bad_value", "exc_type"),
    [
        pytest.param("127.0.0.1", TypeError, id="not-a-list"),
        pytest.param([123], TypeError, id="non-string-entry"),
        pytest.param(["   "], ValueError, id="blank-entry"),
        pytest.param(["not-an-ip"], ValueError, id="invalid-cidr"),
    ],
)
def test_pulsarity_config_rejects_invalid_trusted_proxies(
    bad_value: Any,
    exc_type: type[Exception],
    tmp_path: Path,
) -> None:
    """Invalid trusted_proxies entries fail fast and fall back to defaults on load."""
    with pytest.raises(exc_type):
        PulsarityConfig(
            webserver={"trusted_proxies": bad_value}  # ty: ignore[invalid-argument-type]
        )

    bad_path = tmp_path / "bad_proxies.json"
    bad_path.write_text(
        json.dumps({"webserver": {"trusted_proxies": bad_value}}),
        encoding="utf-8",
    )
    loaded = PulsarityConfig.from_file(bad_path)
    assert loaded.from_save is False
    assert loaded.webserver.trusted_proxies == []


def test_get_sqlite_config_returns_system_and_event_connections() -> None:
    """get_sqlite_config returns system_db and event_db SQLite connection specs."""
    db_cfg = get_sqlite_config()

    assert set(db_cfg.keys()) == {"system_db", "event_db"}
    assert db_cfg["system_db"]["credentials"]["file_path"] == "system.db"
    assert db_cfg["event_db"]["credentials"]["file_path"] == "event.db"


@pytest.mark.parametrize(
    ("debug", "expected_level"),
    [
        pytest.param(True, "DEBUG", id="debug-enabled"),
        pytest.param(False, "INFO", id="debug-disabled"),
    ],
)
def test_generate_logging_config_level(
    debug: bool, expected_level: Literal["INFO", "DEBUG"]
) -> None:
    """generate_logging_config sets logger and handler levels for debug flag."""
    logging_cfg = generate_logging_config(debug=debug)

    assert logging_cfg == generate_default_config(expected_level)
    assert logging_cfg["loggers"]["pulsarity"]["level"] == expected_level
    assert logging_cfg["handlers"]["stdout"]["level"] == expected_level
    assert logging_cfg["handlers"]["file"]["level"] == expected_level


def test_auto_queue_listener_dispatches_records_until_stopped() -> None:
    """AutoQueueListener dispatches queued LogRecords on init and stops on stop()."""
    handled = threading.Event()
    received: list[str] = []

    class _RecordingHandler(logging.Handler):
        @override
        def emit(self, record: logging.LogRecord) -> None:
            received.append(record.getMessage())
            handled.set()

    log_queue: queue.Queue[logging.LogRecord] = queue.Queue()
    listener = AutoQueueListener(log_queue, _RecordingHandler())
    try:
        record = logging.LogRecord("test", logging.INFO, "", 0, "hello", (), None)
        log_queue.put_nowait(record)
        assert handled.wait(timeout=2.0)
        assert received == ["hello"]
    finally:
        listener.stop()

    after_stop = logging.LogRecord("test", logging.INFO, "", 0, "ignored", (), None)
    log_queue.put_nowait(after_stop)
    assert received == ["hello"]


def test_pulsarity_config_race_start_drift_warn_ms_defaults_and_coercion() -> None:
    """PulsarityConfig defaults race_start_drift_warn_ms to 10.0 and coerces ints."""
    default_cfg = PulsarityConfig()
    assert default_cfg.general.race_start_drift_warn_ms == 10.0
    assert isinstance(default_cfg.general.race_start_drift_warn_ms, float)

    int_cfg = PulsarityConfig(general={"race_start_drift_warn_ms": 5})  # ty: ignore[invalid-argument-type]
    assert int_cfg.general.race_start_drift_warn_ms == 5.0
    assert isinstance(int_cfg.general.race_start_drift_warn_ms, float)

    zero_cfg = PulsarityConfig(general={"race_start_drift_warn_ms": 0.0})  # ty: ignore[invalid-argument-type]
    assert zero_cfg.general.race_start_drift_warn_ms == 0.0


@pytest.mark.parametrize(
    ("bad_value", "exc_type"),
    [
        pytest.param(True, TypeError, id="bool"),
        pytest.param("10", TypeError, id="string"),
        pytest.param(-1.0, ValueError, id="negative"),
        pytest.param(float("nan"), ValueError, id="nan"),
        pytest.param(float("inf"), ValueError, id="inf"),
    ],
)
def test_pulsarity_config_rejects_invalid_race_start_drift_warn_ms(
    bad_value: Any, exc_type: type[Exception]
) -> None:
    """Invalid race_start_drift_warn_ms config values raise TypeError/ValueError."""
    with pytest.raises(exc_type):
        PulsarityConfig(general={"race_start_drift_warn_ms": bad_value})  # ty: ignore[invalid-argument-type]
