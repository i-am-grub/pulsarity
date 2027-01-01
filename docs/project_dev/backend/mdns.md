# mDNS Discovery & Self-Signed TLS

Pulsarity includes an `asyncio`-native mDNS responder
(`backend/pulsarity/_core/mdns.py`) backed by `zeroconf` (`AsyncZeroconf`) and
a local Root CA + short-lived leaf TLS certificate generator
(`backend/pulsarity/_core/utils/crypto.py`).

## Advertised mDNS Services

When `mdns.enabled` and `mdns.advertise` are `True` (the defaults in
`config.json`), `MdnsManager.start()` registers two service types for the
webserver:

-   `_pulsarity._tcp.local.` — Pulsarity-specific discovery with TXT records
    (`version`, `scheme`, `path`).
-   `_https._tcp.local.` (when `webserver.using_ssl` is `True`) or
    `_http._tcp.local.` (when plain HTTP is active).

The advertised `.local` hostname is derived from `mdns.hostname` if configured,
or `sanitize_mdns_hostname(general.server_name)`.

## Configuration (`_MdnsConfig` & `_WebserverConfig`)

| Config Key | Default | Purpose |
| :--- | :--- | :--- |
| `mdns.enabled` | `true` | Enable the shared `MdnsManager` on startup |
| `mdns.hostname` | `null` | Optional single-label `.local` hostname override |
| `mdns.advertise` | `true` | Advertise the Pulsarity webserver via mDNS |
| `webserver.self_signed_certs` | `false` | Auto-generate and use a local CA + leaf TLS cert |
| `webserver.ca_key_file` | `null` | Path to local CA private key (defaults to `certs/ca.key`) |

## Self-Signed TLS Certificate Model

When `webserver.self_signed_certs` is `true`, `ensure_self_signed_certs()`
creates and maintains a two-tier local PKI:

1.  **Local Root CA** (`certs/ca.key`, `certs/ca.crt`): EC P-256 CA with
    `BasicConstraints(ca=True, path_length=0)`, `key_cert_sign`/`crl_sign`, a
    1-year backdated `not_valid_before`, and a 10-year lifetime so clients can
    trust the CA once.
2.  **Server Leaf Certificate** (`certs/server.key`, `certs/server.crt`): EC
    P-256 leaf cert (`ca=False`, `digital_signature=True`,
    `ExtendedKeyUsage.SERVER_AUTH`) with a 395-day lifetime and 1-day backdated
    `not_valid_before` (396-day total span, under the 398-day modern browser
    and Apple platform limit), and `SubjectAlternativeName` entries for
    `localhost`, `<mdns_hostname>.local`, `127.0.0.1`, `::1`, and local
    advertised interface IPs.

Private keys are written with `0o600` permissions on POSIX systems. Leaf
certificates are automatically renewed when within 30 days of expiry or when the
expected SANs change.

For airgapped or no-RTC deployments (such as a Raspberry Pi provisioned with NTP
and later booted offline), existing CA and leaf certificates are preserved with
a warning rather than wiped when the system clock is behind
`not_valid_before`, and startup floors certificate time checks against
`general.last_modified_time` in `config.json`.
