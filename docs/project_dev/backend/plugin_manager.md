# Plugin Manager & Installation

## Phase 1: Runtime Discovery & Lifecycle (`plugins/`)

`PluginManager` (`pulsarity._core.plugins.manager`) discovers external Python
packages registered under the `pulsarity.plugins` entry-point group, syncs
`PluginState` rows in `system.db` (defaulting newly discovered plugins to
enabled), validates `PluginMeta` and PEP 440 `pulsarity_version` bounds,
resolves `requires` dependencies topologically, and runs `setup(ctx)` /
`teardown(ctx)` with per-plugin failure isolation and lazy isolated
`plugins_data/<namespace>/` directories.

External plugin loading can be bypassed at boot with `pulsarity --no-plugins`.

## Phase 2: Online Installation Manager (Planned)

> [!NOTE]
> The online plugin installation manager (community registry, PyPI/GitHub
> installer, and Admin UI management routes) is planned to layer on top of
> `PluginManager` (`list_plugins()`, `get_plugin()`, `set_enabled()`).

The installation manager will handle discovering, installing, updating, and
removing external Pulsarity plugins from online registries as well as offline
archives.

## Online Time Validation & TLS Certificate Synergy

Devices deployed on airgapped networks without a hardware RTC (such as a
Raspberry Pi) rely on periodic online sessions—such as initial installation or
checking for plugin updates—to resynchronize their system clock and keep
short-lived self-signed TLS certificates valid. See
[mDNS Discovery & Self-Signed TLS](mdns.md) for how certificates are issued and
preserved across offline reboots.

When the plugin manager performs outbound network checks, it should leverage
that connectivity for two additional safeguards:

1.  **HTTP `Date` header fallback for clock sanity:**
    -   Outbound HTTPS requests to a plugin index or registry include an
        authenticated server `Date` response header.
    -   When the host network blocks NTP (UDP/123) or `systemd-timesyncd` has
        not yet synced, comparing the system clock against the HTTPS `Date`
        header can detect a stale or lagging clock and warn the administrator
        (or supply a reference timestamp floor).
2.  **Post-sync TLS leaf renewal check:**
    -   If the device comes online after an extended airgapped period and the
        system clock jumps forward, the plugin manager can call
        `cert_needs_renewal()` / `ensure_self_signed_certs()` (from
        `pulsarity._core.utils.crypto`) to check whether the 395-day server
        leaf certificate is expiring or expired.
    -   Because `ensure_self_signed_certs()` preserves the existing Local Root
        CA, renewing the leaf certificate does not break trust for clients that
        already installed `ca.crt`; the manager only needs to signal or prompt
        a server restart so Granian loads the renewed leaf certificate.

## See also

-   [mDNS Discovery & Self-Signed TLS](mdns.md)
-   [Plugin Installation](../../plugin_install.md)
