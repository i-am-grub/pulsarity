"""mDNS service advertisement and discovery via ``zeroconf``."""

from __future__ import annotations

import asyncio
import contextlib
import inspect
import ipaddress
import logging
import re
from dataclasses import dataclass
from enum import Enum, auto, unique
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, Protocol, final

import ifaddr
from zeroconf import ServiceStateChange
from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf

import pulsarity
from pulsarity._core.utils import config
from pulsarity._core.utils.config import sanitize_mdns_hostname

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine, Mapping, Sequence
    from types import TracebackType

    from zeroconf import Zeroconf

logger = logging.getLogger(__name__)

PULSARITY_SERVICE_TYPE: Final[str] = "_pulsarity._tcp.local."
HTTP_SERVICE_TYPE: Final[str] = "_http._tcp.local."
HTTPS_SERVICE_TYPE: Final[str] = "_https._tcp.local."

_SERVICE_TYPE_RE: Final[re.Pattern[str]] = re.compile(
    r"^_[a-z0-9][a-z0-9-]*\._(tcp|udp)\.local\.$"
)
_DEFAULT_RESOLVE_TIMEOUT_MS: Final[int] = 3000
_IPV4_VERSION: Final[int] = 4
_MIN_PORT: Final[int] = 1
_MAX_PORT: Final[int] = 65535

type MdnsServiceCallback = Callable[[MdnsServiceEvent], Coroutine[Any, Any, None]]


@unique
class MdnsServiceEventKind(Enum):
    """Lifecycle event kind emitted by an mDNS service browser."""

    ADDED = auto()
    """A matching service instance was discovered on the network."""
    UPDATED = auto()
    """An existing service instance updated its records."""
    REMOVED = auto()
    """A previously discovered service instance left the network."""


@dataclass(frozen=True, slots=True, kw_only=True)
class MdnsServiceInfo:
    """Immutable snapshot of a resolved mDNS service instance."""

    service_type: str
    """Normalized mDNS service type (e.g. ``_pulsarity._tcp.local.``)."""
    name: str
    """Fully qualified service instance name."""
    instance_name: str
    """Human-readable instance label without the service type suffix."""
    hostname: str
    """Target host name advertised by the service (e.g. ``pulsarity.local.``)."""
    port: int
    """TCP or UDP port advertised by the service."""
    addresses: tuple[str, ...]
    """Resolved IPv4 and IPv6 address strings."""
    properties: Mapping[str, str]
    """Decoded TXT record key-value pairs."""


@dataclass(frozen=True, slots=True, kw_only=True)
class MdnsServiceEvent:
    """Event delivered to mDNS browse callbacks on service changes."""

    kind: MdnsServiceEventKind
    """Whether the service was added, updated, or removed."""
    service_type: str
    """Normalized mDNS service type."""
    name: str
    """Fully qualified service instance name."""
    info: MdnsServiceInfo | None
    """Resolved service details, or ``None`` if unavailable on removal."""
    previous_info: MdnsServiceInfo | None = None
    """Previous cached snapshot when ``kind`` is ``UPDATED``, else ``None``."""

    @property
    def addresses_changed(self) -> bool:
        """Return whether an ``UPDATED`` event changed advertised IP addresses."""
        return (
            self.kind is MdnsServiceEventKind.UPDATED
            and self.info is not None
            and self.previous_info is not None
            and self.info.addresses != self.previous_info.addresses
        )


@dataclass(frozen=True, slots=True)
class _BrowseSubscription:
    """Registered browse callback with an optional case-insensitive instance filter."""

    callback: MdnsServiceCallback
    """Async callback invoked for matching service events."""
    instance_name: str | None = None
    """Optional instance label filter (case-insensitive)."""


@dataclass(frozen=True, slots=True, kw_only=True)
class ServerServiceSpec:
    """Specification for an mDNS service advertised by the Pulsarity server."""

    service_type: str
    """Normalized mDNS service type."""
    instance_name: str
    """Human-readable instance name."""
    hostname: str
    """Single-label mDNS hostname (without ``.local.``)."""
    port: int
    """Webserver listening port."""
    properties: Mapping[str, str]
    """TXT record properties to advertise."""


class _ServiceInfoProtocol(Protocol):
    """Structural interface for ``AsyncServiceInfo``."""

    @property
    def name(self) -> str: ...

    @property
    def type(self) -> str: ...

    @property
    def server(self) -> str | None: ...

    @property
    def port(self) -> int | None: ...

    @property
    def properties(self) -> Mapping[bytes, bytes | None]: ...

    def parsed_scoped_addresses(self) -> list[str]: ...

    async def async_request(
        self,
        zc: Zeroconf,
        timeout: float,
    ) -> bool: ...


class _ServiceBrowserProtocol(Protocol):
    """Structural interface for ``AsyncServiceBrowser``."""

    async def async_cancel(self) -> None: ...


class _ZeroconfProtocol(Protocol):
    """Structural interface for ``AsyncZeroconf``."""

    @property
    def zeroconf(self) -> Any: ...

    async def async_register_service(self, info: Any) -> Any: ...

    async def async_unregister_service(self, info: Any) -> Any: ...

    async def async_close(self) -> None: ...


type ZeroconfFactory = Callable[[], _ZeroconfProtocol]
type BrowserFactory = Callable[
    [Any, str, Callable[..., None]],
    _ServiceBrowserProtocol,
]
type ServiceInfoFactory = Callable[..., _ServiceInfoProtocol]


def _default_zeroconf_factory() -> _ZeroconfProtocol:
    """Create the default ``AsyncZeroconf`` instance."""
    return AsyncZeroconf()


def _default_browser_factory(
    zc: Zeroconf,
    service_type: str,
    handler: Callable[..., None],
) -> _ServiceBrowserProtocol:
    """Create the default ``AsyncServiceBrowser`` instance."""
    return AsyncServiceBrowser(zc, service_type, handlers=[handler])


def _default_service_info_factory(
    service_type: str,
    name: str,
    **kwargs: Any,
) -> _ServiceInfoProtocol:
    """Create the default ``AsyncServiceInfo`` instance."""
    return AsyncServiceInfo(service_type, name, **kwargs)


def normalize_service_type(service_type: str) -> str:
    """Normalize and validate an mDNS service type string.

    Accepts forms such as ``_pulsarity._tcp``, ``_pulsarity._tcp.local``, or
    ``_pulsarity._tcp.local.`` and normalizes them to lowercase
    ``_<service>._(tcp|udp).local.``.

    Args:
        service_type: Raw service type string.

    Returns:
        Normalized service type ending with ``.local.``.

    Raises:
        ValueError: If ``service_type`` does not match ``_<name>._(tcp|udp).local.``.
    """
    cleaned = service_type.strip().lower()

    if cleaned.endswith(".local"):
        cleaned = f"{cleaned}."
    elif not cleaned.endswith(".local."):
        cleaned = f"{cleaned.rstrip('.')}.local."

    if not _SERVICE_TYPE_RE.match(cleaned):
        msg = (
            f"Invalid mDNS service type {service_type!r}; "
            "expected format like '_pulsarity._tcp.local.'"
        )
        raise ValueError(msg)

    return cleaned


def extract_instance_name(full_name: str, service_type: str) -> str:
    """Strip the ``.<service_type>`` suffix from a fully qualified mDNS name.

    Args:
        full_name: Fully qualified service instance name.
        service_type: Normalized service type suffix.

    Returns:
        The instance label portion of ``full_name``.
    """
    suffix = f".{service_type}".lower()

    if full_name.lower().endswith(suffix):
        return full_name[: -len(suffix)]

    return full_name


def encode_txt_properties(
    properties: Mapping[str, str] | None,
) -> dict[bytes, bytes]:
    """Encode string TXT record properties to UTF-8 byte mappings."""
    if properties is None:
        return {}

    return {
        key.encode("utf-8"): value.encode("utf-8") for key, value in properties.items()
    }


def decode_txt_properties(
    raw: Mapping[bytes, bytes | None],
) -> Mapping[str, str]:
    """Decode raw ``zeroconf`` TXT record mappings into an immutable str mapping."""
    decoded: dict[str, str] = {}

    for key, value in raw.items():
        key_str = key.decode("utf-8", errors="replace")
        val_str = "" if value is None else value.decode("utf-8", errors="replace")
        decoded[key_str] = val_str

    return MappingProxyType(decoded)


def build_server_service_specs(
    server_name: str,
    hostname: str,
    port: int,
    *,
    using_ssl: bool,
    version: str,
) -> tuple[ServerServiceSpec, ...]:
    """Build the default mDNS service specifications for the Pulsarity server.

    Advertises both ``_pulsarity._tcp.local.`` for Pulsarity-aware clients and
    ``_https._tcp.local.`` (or ``_http._tcp.local.``) for standard browsers and
    service discovery tools.

    Args:
        server_name: Display/instance name of the server.
        hostname: Sanitized single-label mDNS hostname.
        port: Listening TCP port.
        using_ssl: Whether the webserver serves TLS/HTTPS.
        version: Pulsarity application version string.

    Returns:
        Tuple of :class:`ServerServiceSpec` records to register.
    """
    instance = server_name.strip() or "Pulsarity"
    clean_host = sanitize_mdns_hostname(hostname)
    scheme = "https" if using_ssl else "http"
    web_service_type = HTTPS_SERVICE_TYPE if using_ssl else HTTP_SERVICE_TYPE
    properties = MappingProxyType(
        {
            "version": version,
            "scheme": scheme,
            "path": "/",
        }
    )

    return (
        ServerServiceSpec(
            service_type=PULSARITY_SERVICE_TYPE,
            instance_name=instance,
            hostname=clean_host,
            port=port,
            properties=properties,
        ),
        ServerServiceSpec(
            service_type=web_service_type,
            instance_name=instance,
            hostname=clean_host,
            port=port,
            properties=properties,
        ),
    )


def select_advertised_ips(
    bind_host: str,
    interface_ips: Sequence[str],
) -> tuple[str, ...]:
    """Select IP addresses to advertise in mDNS A/AAAA records.

    Args:
        bind_host: Configured webserver bind address.
        interface_ips: Candidate IP strings enumerated from host interfaces.

    Returns:
        Deduplicated tuple of IP strings with IPv4 addresses ordered before IPv6.
    """
    stripped = bind_host.strip()

    if stripped and stripped not in {"0.0.0.0", "::"}:  # noqa: S104
        return (stripped,)

    ipv4: list[str] = []
    ipv6: list[str] = []
    seen: set[str] = set()

    for raw_ip in interface_ips:
        try:
            addr = ipaddress.ip_address(raw_ip.split("%", maxsplit=1)[0])
        except ValueError:
            continue

        if addr.is_loopback or addr.is_unspecified or addr.is_multicast:
            continue

        text = str(addr)

        if text in seen:
            continue

        seen.add(text)

        if addr.version == _IPV4_VERSION:
            ipv4.append(text)
        else:
            ipv6.append(text)

    combined = (*ipv4, *ipv6)
    return combined or ("127.0.0.1",)


def get_local_ip_strings(bind_host: str) -> tuple[str, ...]:
    """Enumerate local network interface IP strings suitable for advertisement.

    Args:
        bind_host: Configured webserver bind address.

    Returns:
        Tuple of selected IP address strings.
    """
    candidates: list[str] = []

    for adapter in ifaddr.get_adapters():
        for adapter_ip in adapter.ips:
            if isinstance(adapter_ip.ip, str):
                candidates.append(adapter_ip.ip)
            else:
                candidates.append(str(adapter_ip.ip[0]))

    return select_advertised_ips(bind_host, candidates)


def _addresses_to_bytes(addresses: Sequence[str]) -> list[bytes]:
    """Convert IP address strings to packed network-order bytes."""
    packed: list[bytes] = []

    for raw_ip in addresses:
        addr = ipaddress.ip_address(raw_ip.split("%", maxsplit=1)[0])
        packed.append(addr.packed)

    return packed


def _to_mdns_service_info(
    service_type: str,
    full_name: str,
    info: _ServiceInfoProtocol,
) -> MdnsServiceInfo:
    """Convert a resolved ``AsyncServiceInfo`` into an immutable snapshot."""
    return MdnsServiceInfo(
        service_type=service_type,
        name=full_name,
        instance_name=extract_instance_name(full_name, service_type),
        hostname=(info.server or "").rstrip("."),
        port=info.port or 0,
        addresses=tuple(info.parsed_scoped_addresses()),
        properties=decode_txt_properties(info.properties),
    )


@final
class MdnsBrowserHandle:
    """Handle for an active mDNS service browse subscription."""

    __slots__ = ("_closed", "_manager", "_service_type", "_token")

    def __init__(
        self,
        manager: MdnsManager,
        service_type: str,
        token: int,
    ) -> None:
        self._manager = manager
        """Owning mDNS manager."""
        self._service_type = service_type
        """Normalized service type being browsed."""
        self._token = token
        """Unique subscription token."""
        self._closed = False
        """Whether this subscription has been closed."""

    @property
    def service_type(self) -> str:
        """Normalized mDNS service type for this subscription."""
        return self._service_type

    async def close(self) -> None:
        """Cancel this browse subscription (idempotent)."""
        if self._closed:
            return

        self._closed = True
        await self._manager._unsubscribe(self._service_type, self._token)

    async def __aenter__(self) -> MdnsBrowserHandle:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.close()


@final
class MdnsRegistrationHandle:
    """Handle for an active mDNS service advertisement."""

    __slots__ = ("_manager", "_name", "_service_type", "_unregistered")

    def __init__(
        self,
        manager: MdnsManager,
        service_type: str,
        name: str,
    ) -> None:
        self._manager = manager
        """Owning mDNS manager."""
        self._service_type = service_type
        """Normalized service type."""
        self._name = name
        """Fully qualified registered service instance name."""
        self._unregistered = False
        """Whether this registration has already been removed."""

    @property
    def service_type(self) -> str:
        """Normalized mDNS service type."""
        return self._service_type

    @property
    def name(self) -> str:
        """Fully qualified registered service instance name."""
        return self._name

    async def unregister(self) -> None:
        """Unregister this service from mDNS (idempotent)."""
        if self._unregistered:
            return

        self._unregistered = True
        await self._manager._unregister_service(self._name)

    async def __aenter__(self) -> MdnsRegistrationHandle:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        await self.unregister()


@final
class MdnsManager:
    """Manages shared mDNS advertisement and service discovery on the event loop."""

    __slots__ = (
        "_aiozc",
        "_browser_factory",
        "_browsers",
        "_discovered",
        "_next_token",
        "_pending_tasks",
        "_registrations",
        "_service_info_factory",
        "_subscribers",
        "_zeroconf_factory",
    )

    def __init__(
        self,
        *,
        zeroconf_factory: ZeroconfFactory = _default_zeroconf_factory,
        browser_factory: BrowserFactory = _default_browser_factory,
        service_info_factory: ServiceInfoFactory = _default_service_info_factory,
    ) -> None:
        self._zeroconf_factory = zeroconf_factory
        """Factory creating ``AsyncZeroconf`` instances."""
        self._browser_factory = browser_factory
        """Factory creating ``AsyncServiceBrowser`` instances."""
        self._service_info_factory = service_info_factory
        """Factory creating ``AsyncServiceInfo`` instances."""
        self._aiozc: _ZeroconfProtocol | None = None
        """Active ``AsyncZeroconf`` instance when running."""
        self._browsers: dict[str, _ServiceBrowserProtocol] = {}
        """Active shared browsers keyed by normalized service type."""
        self._subscribers: dict[str, dict[int, _BrowseSubscription]] = {}
        """Browse subscriptions keyed by service type and subscription token."""
        self._discovered: dict[tuple[str, str], MdnsServiceInfo] = {}
        """Cached discovered services keyed by ``(service_type, full_name)``."""
        self._registrations: dict[str, _ServiceInfoProtocol] = {}
        """Active registered service infos keyed by full service name."""
        self._pending_tasks: set[asyncio.Task[None]] = set()
        """In-flight async resolution and callback dispatch tasks."""
        self._next_token: int = 1
        """Monotonic token counter for browse subscriptions."""

    def is_running(self) -> bool:
        """Return whether the mDNS responder is currently active."""
        return self._aiozc is not None

    async def start(self) -> None:
        """Start the shared mDNS responder and advertise Pulsarity if enabled."""
        if self.is_running():
            return

        configs = config.config_manager

        if not configs.mdns.enabled:
            logger.debug("mDNS is disabled in configuration; skipping startup")
            return

        try:
            self._aiozc = self._zeroconf_factory()
        except OSError:
            logger.warning(
                "Failed to initialize mDNS responder; continuing without mDNS",
                exc_info=True,
            )
            self._aiozc = None
            return

        if not configs.mdns.advertise:
            logger.info("mDNS started (discovery only; server advertisement disabled)")
            return

        hostname = configs.mdns_hostname
        addresses = get_local_ip_strings(configs.webserver.host)
        specs = build_server_service_specs(
            configs.general.server_name,
            hostname,
            configs.webserver.port,
            using_ssl=configs.webserver.using_ssl,
            version=pulsarity.__version__,
        )

        for spec in specs:
            await self.register_service(
                spec.service_type,
                spec.instance_name,
                spec.port,
                hostname=spec.hostname,
                addresses=addresses,
                properties=spec.properties,
            )

        logger.info(
            "mDNS started for host %s.local on port %d",
            hostname,
            configs.webserver.port,
        )

    async def shutdown(self) -> None:
        """Cancel browsers, unregister services, and close ``AsyncZeroconf``."""
        aiozc = self._aiozc

        if aiozc is None:
            return

        for task in tuple(self._pending_tasks):
            task.cancel()

        if self._pending_tasks:
            await asyncio.gather(*self._pending_tasks, return_exceptions=True)
            self._pending_tasks.clear()

        for browser in tuple(self._browsers.values()):
            await browser.async_cancel()

        self._browsers.clear()
        self._subscribers.clear()
        self._discovered.clear()

        for info in tuple(self._registrations.values()):
            await aiozc.async_unregister_service(info)

        self._registrations.clear()
        await aiozc.async_close()
        self._aiozc = None
        logger.info("mDNS shutdown completed")

    async def browse(
        self,
        service_type: str,
        callback: MdnsServiceCallback,
        *,
        instance_name: str | None = None,
    ) -> MdnsBrowserHandle:
        """Subscribe to live add/update/remove events for an mDNS service type.

        Args:
            service_type: Target mDNS service type (e.g. ``_http._tcp.local.``).
            callback: Async callback invoked with :class:`MdnsServiceEvent`.
            instance_name: Optional instance label filter so the callback only
                receives events for that specific device/service instance.

        Returns:
            An :class:`MdnsBrowserHandle` that stops the subscription when closed.

        Raises:
            RuntimeError: If mDNS is not currently running.
            TypeError: If ``callback`` is not an async coroutine function.
            ValueError: If ``service_type`` is invalid or ``instance_name`` is
                blank whitespace.
        """
        if not inspect.iscoroutinefunction(callback):
            msg = "mDNS browse callback must be an async coroutine function"
            raise TypeError(msg)

        instance_filter: str | None = None

        if instance_name is not None:
            instance_filter = instance_name.strip()

            if not instance_filter:
                msg = "mDNS instance_name filter must not be empty"
                raise ValueError(msg)

        normalized_type = normalize_service_type(service_type)
        aiozc = self._require_running()

        token = self._next_token
        self._next_token += 1

        subscribers = self._subscribers.setdefault(normalized_type, {})
        subscribers[token] = _BrowseSubscription(
            callback=callback,
            instance_name=instance_filter,
        )

        if normalized_type not in self._browsers:

            def _on_state_change(
                zeroconf: Zeroconf,
                st_type: str,
                name: str,
                state_change: ServiceStateChange,
            ) -> None:
                _ = zeroconf, st_type
                self._schedule_state_change(normalized_type, name, state_change)

            self._browsers[normalized_type] = self._browser_factory(
                aiozc.zeroconf,
                normalized_type,
                _on_state_change,
            )

        return MdnsBrowserHandle(self, normalized_type, token)

    async def discover(
        self,
        service_type: str,
        *,
        timeout: float = 2.0,
    ) -> tuple[MdnsServiceInfo, ...]:
        """Browse ``service_type`` for ``timeout`` seconds and return matches.

        Args:
            service_type: Target mDNS service type.
            timeout: Discovery window in seconds (must be > 0).

        Returns:
            Tuple of discovered :class:`MdnsServiceInfo` snapshots.

        Raises:
            RuntimeError: If mDNS is not currently running.
            ValueError: If ``timeout <= 0`` or ``service_type`` is invalid.
        """
        if timeout <= 0:
            msg = "Discovery timeout must be greater than 0 seconds"
            raise ValueError(msg)

        normalized_type = normalize_service_type(service_type)

        async def _noop(_event: MdnsServiceEvent) -> None:
            return None

        async with await self.browse(normalized_type, _noop):
            await asyncio.sleep(timeout)
            return self.get_discovered_services(normalized_type)

    def get_discovered_services(
        self,
        service_type: str | None = None,
    ) -> tuple[MdnsServiceInfo, ...]:
        """Return a snapshot of currently cached discovered mDNS services.

        Args:
            service_type: Optional service type filter.

        Returns:
            Tuple of cached :class:`MdnsServiceInfo` records.
        """
        if service_type is None:
            return tuple(self._discovered.values())

        normalized_type = normalize_service_type(service_type)
        return tuple(
            info
            for (st_type, _), info in self._discovered.items()
            if st_type == normalized_type
        )

    async def register_service(  # noqa: PLR0913
        self,
        service_type: str,
        instance_name: str,
        port: int,
        *,
        hostname: str | None = None,
        addresses: Sequence[str] = (),
        properties: Mapping[str, str] | None = None,
    ) -> MdnsRegistrationHandle:
        """Register an mDNS service advertisement on the local network.

        Args:
            service_type: mDNS service type (e.g. ``_pulsarity._tcp.local.``).
            instance_name: Human-readable service instance label.
            port: TCP/UDP port number (1..65535).
            hostname: Optional mDNS hostname (defaults to configured hostname).
            addresses: Optional IP strings (defaults to local interface IPs).
            properties: Optional TXT record string key-value pairs.

        Returns:
            An :class:`MdnsRegistrationHandle` to unregister the service.

        Raises:
            RuntimeError: If mDNS is not currently running.
            ValueError: If ``service_type``, ``instance_name``, or ``port`` is invalid.
        """
        aiozc = self._require_running()
        normalized_type = normalize_service_type(service_type)
        clean_instance = instance_name.strip()

        if not clean_instance:
            msg = "mDNS instance_name must not be empty"
            raise ValueError(msg)

        if isinstance(port, bool) or not (_MIN_PORT <= port <= _MAX_PORT):
            msg = f"Port must be between {_MIN_PORT} and {_MAX_PORT}, got {port}"
            raise ValueError(msg)

        full_name = f"{clean_instance}.{normalized_type}"
        clean_host = sanitize_mdns_hostname(
            hostname or config.config_manager.mdns_hostname
        )
        server_fqdn = f"{clean_host}.local."
        selected_ips = (
            tuple(addresses)
            if addresses
            else get_local_ip_strings(config.config_manager.webserver.host)
        )

        info = self._service_info_factory(
            normalized_type,
            full_name,
            port=port,
            server=server_fqdn,
            addresses=_addresses_to_bytes(selected_ips),
            properties=encode_txt_properties(properties),
        )

        await aiozc.async_register_service(info)
        self._registrations[full_name] = info

        return MdnsRegistrationHandle(self, normalized_type, full_name)

    def _require_running(self) -> _ZeroconfProtocol:
        """Return the active ``AsyncZeroconf`` instance or raise ``RuntimeError``."""
        if self._aiozc is None:
            msg = "mDNS manager is not running"
            raise RuntimeError(msg)

        return self._aiozc

    def _schedule_state_change(
        self,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        """Schedule async resolution and callback dispatch for a browser event."""
        loop = asyncio.get_running_loop()
        task = loop.create_task(
            self._handle_state_change(service_type, name, state_change),
            name=f"mdns_event:{service_type}:{name}",
        )
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)

    async def _handle_state_change(
        self,
        service_type: str,
        name: str,
        state_change: ServiceStateChange,
    ) -> None:
        """Resolve service details (when added/updated) and notify subscribers."""
        aiozc = self._aiozc

        if aiozc is None:
            return

        if state_change is ServiceStateChange.Removed:
            removed_info = self._discovered.pop((service_type, name), None)
            event = MdnsServiceEvent(
                kind=MdnsServiceEventKind.REMOVED,
                service_type=service_type,
                name=name,
                info=removed_info,
            )
            await self._dispatch_event(service_type, event)
            return

        info_obj = self._service_info_factory(service_type, name)
        resolved = await info_obj.async_request(
            aiozc.zeroconf,
            _DEFAULT_RESOLVE_TIMEOUT_MS,
        )

        if not resolved or not self.is_running():
            return

        prior_info = self._discovered.get((service_type, name))
        snapshot = _to_mdns_service_info(service_type, name, info_obj)
        self._discovered[(service_type, name)] = snapshot

        kind = (
            MdnsServiceEventKind.ADDED
            if state_change is ServiceStateChange.Added
            else MdnsServiceEventKind.UPDATED
        )
        event = MdnsServiceEvent(
            kind=kind,
            service_type=service_type,
            name=name,
            info=snapshot,
            previous_info=prior_info if kind is MdnsServiceEventKind.UPDATED else None,
        )
        await self._dispatch_event(service_type, event)

    async def _dispatch_event(
        self,
        service_type: str,
        event: MdnsServiceEvent,
    ) -> None:
        """Invoke matching callbacks for ``service_type`` with error isolation."""
        subscriptions = tuple(self._subscribers.get(service_type, {}).values())
        event_instance = extract_instance_name(event.name, service_type).lower()

        for subscription in subscriptions:
            if (
                subscription.instance_name is not None
                and subscription.instance_name.lower() != event_instance
            ):
                continue

            try:
                await subscription.callback(event)
            except Exception:
                logger.exception(
                    "mDNS browse callback failed for %s (%s)",
                    event.name,
                    service_type,
                )

    async def _unsubscribe(self, service_type: str, token: int) -> None:
        """Remove a subscriber and cancel the shared browser if none remain."""
        subscribers = self._subscribers.get(service_type)

        if subscribers is None:
            return

        subscribers.pop(token, None)

        if subscribers:
            return

        self._subscribers.pop(service_type, None)
        browser = self._browsers.pop(service_type, None)

        for key in tuple(self._discovered):
            if key[0] == service_type:
                self._discovered.pop(key, None)

        if browser is not None:
            with contextlib.suppress(RuntimeError):
                await browser.async_cancel()

    async def _unregister_service(self, full_name: str) -> None:
        """Unregister a previously registered service by full name."""
        info = self._registrations.pop(full_name, None)

        if info is not None and self._aiozc is not None:
            await self._aiozc.async_unregister_service(info)
