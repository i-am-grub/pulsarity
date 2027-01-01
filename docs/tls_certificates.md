# TLS Certificates (Bring Your Own Certs)

Pulsarity supports serving HTTPS directly using your own TLS certificates,
terminating TLS behind a reverse proxy, or auto-generating a local CA and
short-lived leaf certificate for LAN/mDNS use.

## Deployment Options

1.  **Bring your own certificates (recommended for custom domains/PKI):**
    Configure `webserver.cert_file` and `webserver.key_file` in `config.json`
    with `webserver.self_signed_certs` set to `false`.
2.  **Reverse proxy TLS termination:** Terminate HTTPS at Caddy, nginx, or
    Traefik, forward HTTP to Pulsarity, and list the proxy IP/CIDR in
    `webserver.trusted_proxies`.
3.  **Built-in self-signed certificates:** Set `webserver.self_signed_certs`
    to `true` to have Pulsarity manage a local Root CA and 395-day leaf
    certificate automatically. See
    [mDNS Discovery & Self-Signed TLS](project_dev/backend/mdns.md).

## Configuring Your Own Certificates

In `config.json`, set `cert_file` and `key_file` under `webserver` and keep
`self_signed_certs` set to `false` so Pulsarity never modifies or overwrites
your files:

```json
{
    "webserver": {
        "host": "0.0.0.0",
        "port": 443,
        "self_signed_certs": false,
        "cert_file": "/etc/pulsarity/certs/fullchain.pem",
        "key_file": "/etc/pulsarity/certs/privkey.pem",
        "key_password": null,
        "ca_cert_file": null
    }
}
```

### Configuration Notes

-   **Full certificate chain:** Point `cert_file` to a PEM file containing the
    server leaf certificate followed by any intermediate CA certificates (for
    example, Let's Encrypt `fullchain.pem`).
-   **Both `cert_file` and `key_file` are required:** Setting both enables TLS
    in Granian, marks session cookies as `Secure` (`https_only`), and
    advertises `_https._tcp.local.` instead of `_http._tcp.local.` over mDNS.
-   **Encrypted private keys:** If `key_file` is passphrase-protected, set
    `key_password` (otherwise leave it `null`). Keep private key permissions
    restrictive (`chmod 600 privkey.pem`).
-   **Client authentication / CA bundle:** `ca_cert_file` is optional and
    passed to Granian's `ssl_ca` setting when verifying client certificates.
-   **Subject Alternative Names (SANs):** Ensure your certificate's SANs cover
    every hostname or IP clients use to connect (your domain name,
    `<mdns_hostname>.local` if using mDNS, or a static LAN IP).
-   **Renewals:** Granian loads certificate files at startup, so trigger a
    Pulsarity service restart (for example, via a Certbot `--deploy-hook`)
    after renewing certificates on disk.
