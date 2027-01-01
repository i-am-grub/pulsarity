# Plugin Installation Manager (Planned)

> [!NOTE]
> The plugin installation manager is not yet implemented. This document
> captures planned design notes and cross-subsystem integration points so they
> are preserved during implementation.

The plugin installation manager will handle discovering, installing, updating,
and removing external Pulsarity plugins from online registries as well as
offline archives.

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
