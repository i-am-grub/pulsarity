"""Async mDNS service discovery and advertisement for Pulsarity plugins.

Browse live network services with ``browse_services``, run one-shot discovery
with ``discover_services``, inspect cached records with
``get_discovered_services``, and advertise services with ``register_service``.

Invariants:
    - Check ``is_mdns_running()`` or handle ``RuntimeError`` when the server's
      shared mDNS responder is disabled.
    - ``browse_services`` callbacks must be ``async def`` coroutine functions
      (``TypeError`` otherwise).
    - Always close returned ``MdnsBrowserHandle`` and
      ``MdnsRegistrationHandle`` objects via ``async with`` or
      ``await handle.close()``.
    - Multiple plugins browsing the same service type share a single underlying
      mDNS browser.

Example:
    ```python
    from pulsarity.api.mdns import MdnsServiceEvent, browse_services


    async def on_service(event: MdnsServiceEvent) -> None:
        print(event.kind, event.info.instance_name)


    async def watch_timers() -> None:
        async with await browse_services("_http._tcp.local.", on_service):
            ...
    ```

Documentation:
    Run ``pulsarity docs mdns`` for the full guide.
"""

from typing import TYPE_CHECKING

from pulsarity._core import ctx
from pulsarity._core.mdns import (
    MdnsBrowserHandle,
    MdnsRegistrationHandle,
    MdnsServiceCallback,
    MdnsServiceEvent,
    MdnsServiceEventKind,
    MdnsServiceInfo,
)

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

__all__ = (
    "MdnsBrowserHandle",
    "MdnsRegistrationHandle",
    "MdnsServiceCallback",
    "MdnsServiceEvent",
    "MdnsServiceEventKind",
    "MdnsServiceInfo",
    "browse_services",
    "discover_services",
    "get_discovered_services",
    "is_mdns_running",
    "register_service",
)


def is_mdns_running() -> bool:
    """Return whether the server's shared mDNS responder is currently active.

    Returns:
        ``True`` if mDNS is enabled and running, ``False`` otherwise.
    """
    return ctx.mdns_manager.is_running()


def get_discovered_services(
    service_type: str | None = None,
) -> tuple[MdnsServiceInfo, ...]:
    """Return a snapshot of cached mDNS services discovered by active browsers.

    Args:
        service_type: Optional mDNS service type filter (e.g.
            ``"_http._tcp.local."``). When ``None``, returns all cached services.

    Returns:
        Tuple of :class:`MdnsServiceInfo` snapshots.

    Raises:
        ValueError: If ``service_type`` is provided and is not a valid mDNS
            service type.
    """
    return ctx.mdns_manager.get_discovered_services(service_type)


async def browse_services(
    service_type: str,
    callback: MdnsServiceCallback,
    *,
    instance_name: str | None = None,
) -> MdnsBrowserHandle:
    """Subscribe to live add, update, and remove events for an mDNS service type.

    The returned handle supports ``async with`` or explicit ``await
    handle.close()``. Multiple plugins browsing the same service type share a
    single underlying mDNS browser.

    Args:
        service_type: Target mDNS service type (e.g. ``"_http._tcp.local."`` or
            ``"_pulsarity._tcp"``).
        callback: Async coroutine function invoked with an
            :class:`MdnsServiceEvent` when matching services change.
        instance_name: Optional instance label filter so ``callback`` only
            receives events for that specific device/service instance.

    Returns:
        An :class:`MdnsBrowserHandle` controlling the subscription lifetime.

    Raises:
        RuntimeError: If the mDNS responder is not running.
        TypeError: If ``callback`` is not an async coroutine function.
        ValueError: If ``service_type`` is invalid or ``instance_name`` is
            blank whitespace.
    """
    return await ctx.mdns_manager.browse(
        service_type,
        callback,
        instance_name=instance_name,
    )


async def discover_services(
    service_type: str,
    *,
    timeout: float = 2.0,
) -> tuple[MdnsServiceInfo, ...]:
    """Perform a one-shot mDNS browse for ``timeout`` seconds.

    Args:
        service_type: Target mDNS service type (e.g. ``"_http._tcp.local."``).
        timeout: Discovery window in seconds (must be greater than ``0``).

    Returns:
        Tuple of :class:`MdnsServiceInfo` records discovered during the window.

    Raises:
        RuntimeError: If the mDNS responder is not running.
        ValueError: If ``timeout <= 0`` or ``service_type`` is invalid.
    """
    return await ctx.mdns_manager.discover(service_type, timeout=timeout)


async def register_service(  # noqa: PLR0913
    service_type: str,
    instance_name: str,
    port: int,
    *,
    hostname: str | None = None,
    addresses: Sequence[str] = (),
    properties: Mapping[str, str] | None = None,
) -> MdnsRegistrationHandle:
    """Advertise an mDNS service on the local network.

    Args:
        service_type: mDNS service type (e.g. ``"_pulsarity._tcp.local."``).
        instance_name: Human-readable service instance name.
        port: Listening TCP or UDP port (``1`` to ``65535``).
        hostname: Optional single-label mDNS hostname (defaults to the server's
            configured mDNS hostname).
        addresses: Optional IPv4/IPv6 strings to advertise (defaults to local
            interface addresses).
        properties: Optional TXT record key-value string pairs.

    Returns:
        An :class:`MdnsRegistrationHandle` to unregister the service when done.

    Raises:
        RuntimeError: If the mDNS responder is not running.
        ValueError: If ``service_type``, ``instance_name``, or ``port`` is
            invalid.
    """
    return await ctx.mdns_manager.register_service(
        service_type,
        instance_name,
        port,
        hostname=hostname,
        addresses=addresses,
        properties=properties,
    )
