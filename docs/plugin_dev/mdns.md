# mDNS Discovery & Advertisement

`pulsarity.api.mdns` exposes the shared `asyncio`-native mDNS responder for
discovering devices on the local network and advertising plugin services.

## Checking Responder Status

Use {py:func}`~pulsarity.api.mdns.is_mdns_running` before calling discovery or
registration helpers if mDNS may be disabled in `config.json`:

```python
from pulsarity.api.mdns import is_mdns_running

if is_mdns_running():
    ...
```

## Browsing for Services

Use {py:func}`~pulsarity.api.mdns.browse_services` to receive
{py:class}`~pulsarity.api.mdns.MdnsServiceEvent` updates as devices appear,
update their TXT/address records, or leave the network. Multiple plugins
browsing the same service type share a single underlying browser.

```python
from pulsarity.api.mdns import (
    MdnsServiceEvent,
    MdnsServiceEventKind,
    browse_services,
)


async def on_device_change(event: MdnsServiceEvent) -> None:
    if event.kind is MdnsServiceEventKind.ADDED and event.info is not None:
        print(event.info.instance_name, event.info.addresses, event.info.port)


handle = await browse_services("_http._tcp.local.", on_device_change)
# Later, when shutting down:
await handle.close()
```

### Tracking a Specific Device Across DHCP IP Changes

Timer plugins can pass `instance_name` to
{py:func}`~pulsarity.api.mdns.browse_services` to watch a single device and
check `event.addresses_changed` (along with `event.previous_info`) when its DHCP
lease updates:

```python
async def on_timer_update(event: MdnsServiceEvent) -> None:
    if event.addresses_changed and event.info is not None:
        new_ip = event.info.addresses[0]
        ...


handle = await browse_services(
    "_pulsarity-timer._tcp.local.",
    on_timer_update,
    instance_name="TrackTimer-01",
)
```

## One-Shot Discovery & Cached Snapshot

-   Use {py:func}`~pulsarity.api.mdns.discover_services` to browse for a fixed
    `timeout` window and return the resolved
    {py:class}`~pulsarity.api.mdns.MdnsServiceInfo` records.
-   Use {py:func}`~pulsarity.api.mdns.get_discovered_services` to read the
    current cached snapshot from active browsers without waiting.

## Advertising a Service

Use {py:func}`~pulsarity.api.mdns.register_service` to advertise a custom
service on the local network, and `await handle.unregister()` (or
`async with handle:`) to remove it when no longer needed.
