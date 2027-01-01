"""Tests for shared mDNS discovery, advertisement, and pulsarity.api.mdns."""

from __future__ import annotations

import asyncio
from types import MappingProxyType
from typing import TYPE_CHECKING, Any

import pytest
from pulsarity._core import ctx
from pulsarity._core.mdns import (
    HTTP_SERVICE_TYPE,
    HTTPS_SERVICE_TYPE,
    PULSARITY_SERVICE_TYPE,
    MdnsManager,
    MdnsServiceEvent,
    MdnsServiceEventKind,
    build_server_service_specs,
    decode_txt_properties,
    encode_txt_properties,
    extract_instance_name,
    normalize_service_type,
    select_advertised_ips,
)
from pulsarity._core.utils import config
from pulsarity._core.utils.config import PulsarityConfig
from pulsarity.api import mdns as api_mdns
from zeroconf import ServiceStateChange

if TYPE_CHECKING:
    from collections.abc import Callable


class _FakeServiceInfo:
    """In-memory fake for ``AsyncServiceInfo``."""

    def __init__(  # noqa: PLR0913
        self,
        service_type: str,
        name: str,
        *,
        port: int | None = None,
        server: str | None = None,
        addresses: list[bytes] | None = None,
        properties: dict[bytes, bytes] | None = None,
    ) -> None:
        self.type = service_type
        self.name = name
        self.port = port
        self.server = server
        self.raw_addresses = addresses or []
        self.properties: dict[bytes, bytes | None] = dict(properties or {})
        self._resolved_addresses: list[str] = []
        self.request_result = True

    def parsed_scoped_addresses(self) -> list[str]:
        return list(self._resolved_addresses)

    async def async_request(self, zc: Any, timeout: float) -> bool:
        _ = timeout
        record = zc.remote_services.get((self.type, self.name))

        if record is None or not self.request_result:
            return False

        self.server = record["server"]
        self.port = record["port"]
        self._resolved_addresses = list(record["addresses"])
        self.properties = dict(record["properties"])
        return True


class _FakeBrowser:
    """In-memory fake for ``AsyncServiceBrowser``."""

    def __init__(
        self,
        zc: _FakeZeroconfCore,
        service_type: str,
        handler: Callable[..., None],
    ) -> None:
        self.zc = zc
        self.service_type = service_type
        self.handler = handler
        self.cancelled = False

    async def async_cancel(self) -> None:
        self.cancelled = True


class _FakeZeroconfCore:
    """In-memory fake underlying ``Zeroconf`` object."""

    def __init__(self) -> None:
        self.remote_services: dict[tuple[str, str], dict[str, Any]] = {}


class _FakeAsyncZeroconf:
    """In-memory fake for ``AsyncZeroconf``."""

    def __init__(self) -> None:
        self.zeroconf = _FakeZeroconfCore()
        self.registered: list[_FakeServiceInfo] = []
        self.unregistered: list[_FakeServiceInfo] = []
        self.closed = False
        self.browsers: list[_FakeBrowser] = []

    async def async_register_service(self, info: _FakeServiceInfo) -> None:
        self.registered.append(info)

    async def async_unregister_service(self, info: _FakeServiceInfo) -> None:
        self.unregistered.append(info)

    async def async_close(self) -> None:
        self.closed = True


def _build_fake_manager() -> tuple[MdnsManager, _FakeAsyncZeroconf]:
    """Construct an ``MdnsManager`` wired to in-memory zeroconf fakes."""
    fake_zc = _FakeAsyncZeroconf()

    def _browser_factory(
        zc: Any,
        service_type: str,
        handler: Callable[..., None],
    ) -> _FakeBrowser:
        browser = _FakeBrowser(zc, service_type, handler)
        fake_zc.browsers.append(browser)
        return browser

    def _info_factory(service_type: str, name: str, **kwargs: Any) -> _FakeServiceInfo:
        return _FakeServiceInfo(service_type, name, **kwargs)

    manager = MdnsManager(
        zeroconf_factory=lambda: fake_zc,
        browser_factory=_browser_factory,
        service_info_factory=_info_factory,
    )
    return manager, fake_zc


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("_pulsarity._tcp", "_pulsarity._tcp.local.", id="short-tcp"),
        pytest.param("_HTTP._TCP.LOCAL", "_http._tcp.local.", id="upper-local"),
        pytest.param("_osc._udp.local.", "_osc._udp.local.", id="full-udp"),
    ],
)
def test_normalize_service_type_valid(raw: str, expected: str) -> None:
    """normalize_service_type normalizes valid TCP/UDP service types."""
    assert normalize_service_type(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        pytest.param("", id="empty"),
        pytest.param("http.local.", id="missing-underscore"),
        pytest.param("_http._sctp.local.", id="unsupported-proto"),
        pytest.param("_bad.._tcp.local.", id="extra-dot"),
    ],
)
def test_normalize_service_type_invalid_raises(raw: str) -> None:
    """normalize_service_type rejects malformed mDNS service type strings."""
    with pytest.raises(ValueError, match="Invalid mDNS service type"):
        normalize_service_type(raw)


def test_extract_instance_name_and_txt_codecs() -> None:
    """extract_instance_name and TXT codecs handle suffixes, None, and UTF-8."""
    assert (
        extract_instance_name("Track A._pulsarity._tcp.local.", PULSARITY_SERVICE_TYPE)
        == "Track A"
    )
    assert extract_instance_name("UnmatchedName", PULSARITY_SERVICE_TYPE) == (
        "UnmatchedName"
    )

    assert encode_txt_properties(None) == {}
    encoded = encode_txt_properties({"version": "5.0.0", "scheme": "https"})
    assert encoded == {b"version": b"5.0.0", b"scheme": b"https"}

    decoded = decode_txt_properties({b"version": b"5.0.0", b"flag": None})
    assert isinstance(decoded, MappingProxyType)
    assert decoded == {"version": "5.0.0", "flag": ""}


@pytest.mark.parametrize(
    ("using_ssl", "expected_web_type", "expected_scheme"),
    [
        pytest.param(False, HTTP_SERVICE_TYPE, "http", id="plain-http"),
        pytest.param(True, HTTPS_SERVICE_TYPE, "https", id="https"),
    ],
)
def test_build_server_service_specs(
    using_ssl: bool, expected_web_type: str, expected_scheme: str
) -> None:
    """build_server_service_specs emits _pulsarity._tcp and _http(s)._tcp specs."""
    specs = build_server_service_specs(
        "  My Track  ",
        "My Track",
        8443,
        using_ssl=using_ssl,
        version="5.0.0",
    )

    assert [spec.service_type for spec in specs] == [
        PULSARITY_SERVICE_TYPE,
        expected_web_type,
    ]
    assert specs[0].instance_name == "My Track"
    assert specs[0].hostname == "my-track"
    assert specs[0].port == 8443
    assert specs[0].properties["scheme"] == expected_scheme
    assert specs[0].properties["version"] == "5.0.0"


def test_select_advertised_ips_filters_and_orders() -> None:
    """select_advertised_ips respects explicit bind hosts and orders LAN IPs."""
    assert select_advertised_ips("192.168.1.40", ["10.0.0.5"]) == ("192.168.1.40",)
    assert select_advertised_ips(
        "0.0.0.0",  # noqa: S104
        ["127.0.0.1", "::1", "fe80::1%eth0", "192.168.1.40", "192.168.1.40", "0.0.0.0"],  # noqa: S104
    ) == ("192.168.1.40", "fe80::1")
    assert select_advertised_ips("::", ["invalid-ip", "127.0.0.1"]) == ("127.0.0.1",)


async def test_mdns_manager_start_registers_server_services_and_shuts_down(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MdnsManager.start advertises server services and shutdown cleans up."""
    cfg = PulsarityConfig()
    cfg.general.server_name = "Main Track"
    cfg.webserver.port = 5050
    cfg.webserver.self_signed_certs = True
    monkeypatch.setattr(config, "config_manager", cfg)
    monkeypatch.setattr(
        "pulsarity._core.mdns.get_local_ip_strings",
        lambda _host: ("192.168.1.100",),
    )

    manager, fake_zc = _build_fake_manager()
    await manager.start()

    assert manager.is_running() is True
    assert [info.type for info in fake_zc.registered] == [
        PULSARITY_SERVICE_TYPE,
        HTTPS_SERVICE_TYPE,
    ]
    assert all(info.port == 5050 for info in fake_zc.registered)

    # Idempotent second start
    await manager.start()
    assert len(fake_zc.registered) == 2

    await manager.shutdown()
    assert manager.is_running() is False
    assert fake_zc.closed is True
    assert len(fake_zc.unregistered) == 2


async def test_mdns_manager_disabled_and_advertise_false_and_oserror(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MdnsManager respects disabled/advertise flags and handles OSError gracefully."""
    cfg = PulsarityConfig()
    cfg.mdns.enabled = False
    monkeypatch.setattr(config, "config_manager", cfg)

    manager, fake_zc = _build_fake_manager()
    await manager.start()
    assert manager.is_running() is False

    cfg.mdns.enabled = True
    cfg.mdns.advertise = False
    await manager.start()
    assert manager.is_running() is True
    assert fake_zc.registered == []
    await manager.shutdown()

    def _failing_factory() -> Any:
        msg = "multicast unavailable"
        raise OSError(msg)

    failing_manager = MdnsManager(zeroconf_factory=_failing_factory)
    await failing_manager.start()
    assert failing_manager.is_running() is False


async def test_mdns_api_browse_events_and_handle_sharing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pulsarity.api.mdns shares browsers, isolates callbacks, and tracks updates."""
    cfg = PulsarityConfig()
    cfg.mdns.advertise = False
    monkeypatch.setattr(config, "config_manager", cfg)

    manager, fake_zc = _build_fake_manager()
    ctx.mdns_manager = manager
    await manager.start()
    assert api_mdns.is_mdns_running() is True

    received: list[MdnsServiceEvent] = []
    ready_event = asyncio.Event()

    async def _good_callback(event: MdnsServiceEvent) -> None:
        received.append(event)
        ready_event.set()

    async def _bad_callback(_event: MdnsServiceEvent) -> None:
        msg = "plugin bug"
        raise RuntimeError(msg)

    handle1 = await api_mdns.browse_services("_http._tcp", _good_callback)
    handle2 = await api_mdns.browse_services("_http._tcp.local.", _bad_callback)
    assert len(fake_zc.browsers) == 1
    browser = fake_zc.browsers[0]

    full_name = "Node1._http._tcp.local."
    fake_zc.zeroconf.remote_services[(HTTP_SERVICE_TYPE, full_name)] = {
        "server": "node1.local.",
        "port": 8080,
        "addresses": ["192.168.1.55"],
        "properties": {b"role": b"timer"},
    }

    browser.handler(
        fake_zc.zeroconf, HTTP_SERVICE_TYPE, full_name, ServiceStateChange.Added
    )
    await ready_event.wait()
    ready_event.clear()

    assert len(received) == 1
    assert received[0].kind is MdnsServiceEventKind.ADDED
    assert received[0].info is not None
    assert (
        received[0].info.instance_name,
        received[0].info.hostname,
        received[0].info.port,
        received[0].info.addresses,
        received[0].info.properties,
    ) == ("Node1", "node1.local", 8080, ("192.168.1.55",), {"role": "timer"})

    cached = api_mdns.get_discovered_services(HTTP_SERVICE_TYPE)
    assert len(cached) == 1
    assert api_mdns.get_discovered_services() == cached

    fake_zc.zeroconf.remote_services[(HTTP_SERVICE_TYPE, full_name)]["port"] = 8081
    browser.handler(
        fake_zc.zeroconf, HTTP_SERVICE_TYPE, full_name, ServiceStateChange.Updated
    )
    await ready_event.wait()
    ready_event.clear()
    assert received[-1].kind is MdnsServiceEventKind.UPDATED
    assert received[-1].info is not None
    assert received[-1].previous_info is not None
    assert (received[-1].info.port, received[-1].previous_info.port) == (8081, 8080)
    assert received[-1].addresses_changed is False

    browser.handler(
        fake_zc.zeroconf, HTTP_SERVICE_TYPE, full_name, ServiceStateChange.Removed
    )
    await ready_event.wait()
    assert received[-1].kind is MdnsServiceEventKind.REMOVED
    assert api_mdns.get_discovered_services(HTTP_SERVICE_TYPE) == ()

    await handle1.close()
    assert browser.cancelled is False
    await handle2.close()
    await handle2.close()
    assert browser.cancelled is True


async def test_mdns_api_instance_filter_and_addresses_changed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """browse_services filters by instance_name and flags DHCP IP changes."""
    cfg = PulsarityConfig()
    cfg.mdns.advertise = False
    monkeypatch.setattr(config, "config_manager", cfg)

    manager, fake_zc = _build_fake_manager()
    ctx.mdns_manager = manager
    await manager.start()

    events: list[MdnsServiceEvent] = []
    ready = asyncio.Event()

    async def _on_event(event: MdnsServiceEvent) -> None:
        events.append(event)
        ready.set()

    with pytest.raises(ValueError, match="instance_name"):
        await api_mdns.browse_services(HTTP_SERVICE_TYPE, _on_event, instance_name="  ")

    async with await api_mdns.browse_services(
        HTTP_SERVICE_TYPE,
        _on_event,
        instance_name="timer-01",
    ):
        browser = fake_zc.browsers[0]
        target = "Timer-01._http._tcp.local."
        other = "Timer-02._http._tcp.local."

        fake_zc.zeroconf.remote_services[(HTTP_SERVICE_TYPE, target)] = {
            "server": "timer-01.local.",
            "port": 8080,
            "addresses": ["192.168.1.50"],
            "properties": {},
        }
        fake_zc.zeroconf.remote_services[(HTTP_SERVICE_TYPE, other)] = {
            "server": "timer-02.local.",
            "port": 8080,
            "addresses": ["192.168.1.51"],
            "properties": {},
        }

        browser.handler(
            fake_zc.zeroconf, HTTP_SERVICE_TYPE, other, ServiceStateChange.Added
        )
        browser.handler(
            fake_zc.zeroconf, HTTP_SERVICE_TYPE, target, ServiceStateChange.Added
        )
        await ready.wait()
        ready.clear()

        assert [e.name for e in events] == [target]
        assert events[-1].addresses_changed is False

        fake_zc.zeroconf.remote_services[(HTTP_SERVICE_TYPE, target)]["addresses"] = [
            "192.168.1.99"
        ]
        browser.handler(
            fake_zc.zeroconf, HTTP_SERVICE_TYPE, target, ServiceStateChange.Updated
        )
        await ready.wait()

        assert events[-1].addresses_changed is True
        assert events[-1].previous_info is not None
        assert events[-1].previous_info.addresses == ("192.168.1.50",)
        assert events[-1].info is not None
        assert events[-1].info.addresses == ("192.168.1.99",)


async def test_mdns_api_discover_and_register_service(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """pulsarity.api.mdns supports one-shot discovery and service registration."""
    cfg = PulsarityConfig()
    cfg.mdns.advertise = False
    monkeypatch.setattr(config, "config_manager", cfg)

    manager, fake_zc = _build_fake_manager()
    ctx.mdns_manager = manager
    await manager.start()

    # Register & unregister custom service via context manager
    async with await api_mdns.register_service(
        "_osc._udp",
        "RaceDisplay",
        9000,
        addresses=["192.168.1.10"],
        properties={"display": "led"},
    ) as reg:
        assert reg.name == "RaceDisplay._osc._udp.local."
        assert len(fake_zc.registered) == 1

    assert len(fake_zc.unregistered) == 1

    # One-shot discover
    discovered = await api_mdns.discover_services(HTTP_SERVICE_TYPE, timeout=0.01)
    assert discovered == ()


async def test_mdns_api_validation_and_stopped_errors() -> None:
    """pulsarity.api.mdns validates arguments and rejects calls when stopped."""
    manager, _ = _build_fake_manager()
    ctx.mdns_manager = manager

    assert api_mdns.is_mdns_running() is False

    async def _cb(_evt: MdnsServiceEvent) -> None:
        return None

    with pytest.raises(RuntimeError, match="not running"):
        await api_mdns.browse_services(HTTP_SERVICE_TYPE, _cb)

    with pytest.raises(RuntimeError, match="not running"):
        await api_mdns.register_service(HTTP_SERVICE_TYPE, "Dev", 8080)

    with pytest.raises(TypeError, match="async coroutine"):
        await api_mdns.browse_services(HTTP_SERVICE_TYPE, lambda _e: None)  # ty: ignore[invalid-argument-type]

    with pytest.raises(ValueError, match="timeout"):
        await api_mdns.discover_services(HTTP_SERVICE_TYPE, timeout=0)

    await manager.start()

    with pytest.raises(ValueError, match="instance_name"):
        await api_mdns.register_service(HTTP_SERVICE_TYPE, "   ", 8080)

    with pytest.raises(ValueError, match="Port"):
        await api_mdns.register_service(HTTP_SERVICE_TYPE, "Dev", 70000)

    with pytest.raises(ValueError, match="Port"):
        await api_mdns.register_service(HTTP_SERVICE_TYPE, "Dev", True)
