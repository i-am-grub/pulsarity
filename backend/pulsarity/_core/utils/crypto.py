"""Cryptography and local TLS certificate management for Pulsarity."""

import datetime as dt
import ipaddress
import logging
import os
from typing import TYPE_CHECKING, Final

from cryptography import x509
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

type IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address

_CA_VALIDITY_DAYS: Final[int] = 365 * 10
_CA_BACKDATE: Final[dt.timedelta] = dt.timedelta(days=365)
_LEAF_VALIDITY_DAYS: Final[int] = 395
_LEAF_BACKDATE: Final[dt.timedelta] = dt.timedelta(days=1)
_RENEW_BEFORE_EXPIRY: Final[dt.timedelta] = dt.timedelta(days=30)

logger = logging.getLogger(__name__)


def resolve_cert_reference_time(
    now: dt.datetime,
    floor_time: dt.datetime | None = None,
) -> dt.datetime:
    """Return ``now`` clamped up to ``floor_time`` when the system clock lags.

    Args:
        now: Current UTC system timestamp.
        floor_time: Optional persisted timestamp (e.g. ``last_modified_time``)
            used as a lower bound if the device has no RTC.

    Returns:
        ``floor_time`` normalized to UTC if it is later than ``now``, otherwise
        ``now``.
    """
    if floor_time is None:
        return now

    floor_utc = (
        floor_time.replace(tzinfo=dt.UTC)
        if floor_time.tzinfo is None
        else floor_time.astimezone(dt.UTC)
    )
    return max(now, floor_utc)


def normalize_san_entries(
    dns_names: Sequence[str] = (),
    ip_addresses: Sequence[str | IPAddress] = (),
) -> tuple[tuple[str, ...], tuple[IPAddress, ...]]:
    """Normalize and deduplicate SAN DNS names and IP addresses.

    Always includes ``localhost``, ``127.0.0.1``, and ``::1`` so local loopback
    connections validate cleanly alongside LAN and ``.local`` names.

    Args:
        dns_names: Candidate DNS names (e.g. ``pulsarity.local``).
        ip_addresses: Candidate IPv4/IPv6 addresses or strings.

    Returns:
        A ``(dns_names, ip_addresses)`` tuple with deduplicated, normalized
        entries in deterministic order.
    """
    normalized_dns: list[str] = ["localhost"]
    seen_dns: set[str] = {"localhost"}

    for raw_name in dns_names:
        cleaned = raw_name.strip().rstrip(".").lower()

        if cleaned and cleaned not in seen_dns:
            seen_dns.add(cleaned)
            normalized_dns.append(cleaned)

    loopback_ips: tuple[IPAddress, ...] = (
        ipaddress.IPv4Address("127.0.0.1"),
        ipaddress.IPv6Address("::1"),
    )
    normalized_ips: list[IPAddress] = list(loopback_ips)
    seen_ips: set[IPAddress] = set(loopback_ips)

    for raw_ip in ip_addresses:
        parsed = (
            ipaddress.ip_address(raw_ip.strip()) if isinstance(raw_ip, str) else raw_ip
        )

        if not parsed.is_unspecified and parsed not in seen_ips:
            seen_ips.add(parsed)
            normalized_ips.append(parsed)

    return tuple(normalized_dns), tuple(normalized_ips)


def cert_needs_renewal(
    cert: x509.Certificate,
    *,
    expected_dns_names: Sequence[str] = (),
    expected_ip_addresses: Sequence[str | IPAddress] = (),
    now: dt.datetime | None = None,
    renew_before: dt.timedelta = _RENEW_BEFORE_EXPIRY,
) -> bool:
    """Return whether a leaf server certificate should be regenerated.

    Args:
        cert: Existing X.509 leaf certificate to inspect.
        expected_dns_names: DNS SANs that must be present.
        expected_ip_addresses: IP SANs that must be present.
        now: Reference UTC timestamp (defaults to ``datetime.now(UTC)``).
        renew_before: Renewal window before ``not_valid_after_utc``.

    Returns:
        ``True`` if the certificate is expiring within ``renew_before``, missing
        ``SubjectAlternativeName``, or missing any expected DNS/IP SAN entry.
    """
    current_time = now if now is not None else dt.datetime.now(dt.UTC)

    if cert.not_valid_before_utc > current_time:
        logger.warning(
            "Server TLS certificate not_valid_before (%s) is ahead of system "
            "clock (%s); system clock may be stale",
            cert.not_valid_before_utc,
            current_time,
        )

    if cert.not_valid_after_utc <= current_time + renew_before:
        return True

    try:
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return True

    expected_dns, expected_ips = normalize_san_entries(
        expected_dns_names,
        expected_ip_addresses,
    )
    present_dns = {name.lower() for name in san.get_values_for_type(x509.DNSName)}
    present_ips = set(san.get_values_for_type(x509.IPAddress))

    return any(name not in present_dns for name in expected_dns) or any(
        ip not in present_ips for ip in expected_ips
    )


def _write_private_key(key: ec.EllipticCurvePrivateKey, path: Path) -> None:
    """Write a PKCS8 PEM private key with restrictive POSIX permissions."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        ),
    )

    if os.name == "posix":
        path.chmod(0o600)


def _write_cert(cert: x509.Certificate, path: Path) -> None:
    """Write an X.509 certificate in PEM format."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(cert.public_bytes(encoding=serialization.Encoding.PEM))


def generate_local_ca(
    ca_key_file: Path,
    ca_cert_file: Path,
    *,
    common_name: str = "Pulsarity Local CA",
    validity_days: int = _CA_VALIDITY_DAYS,
    now: dt.datetime | None = None,
) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate]:
    """Generate a local root CA keypair and self-signed CA certificate.

    Args:
        ca_key_file: Destination path for the CA private key PEM.
        ca_cert_file: Destination path for the CA certificate PEM.
        common_name: Common Name for the CA subject and issuer.
        validity_days: CA certificate lifetime in days.
        now: Reference UTC timestamp (defaults to ``datetime.now(UTC)``).

    Returns:
        The generated ``(ca_key, ca_cert)`` pair.
    """
    current_time = now if now is not None else dt.datetime.now(dt.UTC)
    ca_key = ec.generate_private_key(ec.SECP256R1())
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])

    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(current_time - _CA_BACKDATE)
        .not_valid_after(current_time + dt.timedelta(days=validity_days))
        .add_extension(
            x509.BasicConstraints(ca=True, path_length=0),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    _write_private_key(ca_key, ca_key_file)
    _write_cert(ca_cert, ca_cert_file)

    return ca_key, ca_cert


def generate_server_cert(  # noqa: PLR0913
    key_file: Path,
    cert_file: Path,
    *,
    ca_key: ec.EllipticCurvePrivateKey,
    ca_cert: x509.Certificate,
    dns_names: Sequence[str] = (),
    ip_addresses: Sequence[str | IPAddress] = (),
    common_name: str = "Pulsarity Webserver",
    validity_days: int = _LEAF_VALIDITY_DAYS,
    now: dt.datetime | None = None,
) -> x509.Certificate:
    """Generate a short-lived TLS server certificate signed by the local CA.

    Args:
        key_file: Destination path for the server private key PEM.
        cert_file: Destination path for the server certificate PEM.
        ca_key: Signing local CA private key.
        ca_cert: Signing local CA certificate.
        dns_names: DNS SAN entries (``localhost`` is always included).
        ip_addresses: IP SAN entries (``127.0.0.1`` and ``::1`` always included).
        common_name: Common Name for the server certificate subject.
        validity_days: Leaf certificate lifetime in days (defaults to 365).
        now: Reference UTC timestamp (defaults to ``datetime.now(UTC)``).

    Returns:
        The generated and signed server :class:`x509.Certificate`.
    """
    current_time = now if now is not None else dt.datetime.now(dt.UTC)
    leaf_key = ec.generate_private_key(ec.SECP256R1())
    normalized_dns, normalized_ips = normalize_san_entries(dns_names, ip_addresses)
    san_entries: list[x509.GeneralName] = [
        *(x509.DNSName(name) for name in normalized_dns),
        *(x509.IPAddress(ip) for ip in normalized_ips),
    ]

    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(leaf_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(current_time - _LEAF_BACKDATE)
        .not_valid_after(current_time + dt.timedelta(days=validity_days))
        .add_extension(
            x509.BasicConstraints(ca=False, path_length=None),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .add_extension(
            x509.SubjectAlternativeName(san_entries),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    _write_private_key(leaf_key, key_file)
    _write_cert(cert, cert_file)

    return cert


def _load_valid_ca(
    ca_key_file: Path,
    ca_cert_file: Path,
    now: dt.datetime,
) -> tuple[ec.EllipticCurvePrivateKey, x509.Certificate] | None:
    """Load an existing CA key/cert pair if present, matching, and not expiring."""
    if not ca_key_file.is_file() or not ca_cert_file.is_file():
        return None

    try:
        ca_key = serialization.load_pem_private_key(
            ca_key_file.read_bytes(), password=None
        )
        ca_cert = x509.load_pem_x509_certificate(ca_cert_file.read_bytes())
    except OSError, ValueError:
        return None

    if not isinstance(ca_key, ec.EllipticCurvePrivateKey):
        return None

    if ca_key.public_key() != ca_cert.public_key():
        return None

    if ca_cert.not_valid_after_utc <= now + _RENEW_BEFORE_EXPIRY:
        return None

    if ca_cert.not_valid_before_utc > now:
        logger.warning(
            "Local CA not_valid_before (%s) is ahead of system clock (%s); "
            "reusing existing CA",
            ca_cert.not_valid_before_utc,
            now,
        )

    return ca_key, ca_cert


def _leaf_is_valid(  # noqa: PLR0913
    key_file: Path,
    cert_file: Path,
    ca_cert: x509.Certificate,
    *,
    dns_names: Sequence[str],
    ip_addresses: Sequence[str | IPAddress],
    now: dt.datetime,
) -> bool:
    """Return whether an existing leaf key/cert pair is valid for the CA and SANs."""
    if not key_file.is_file() or not cert_file.is_file():
        return False

    try:
        leaf_key = serialization.load_pem_private_key(
            key_file.read_bytes(), password=None
        )
        leaf_cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
    except OSError, ValueError:
        return False

    if not isinstance(leaf_key, ec.EllipticCurvePrivateKey):
        return False

    if leaf_key.public_key() != leaf_cert.public_key():
        return False

    try:
        leaf_cert.verify_directly_issued_by(ca_cert)
    except ValueError, TypeError, InvalidSignature:
        return False

    return not cert_needs_renewal(
        leaf_cert,
        expected_dns_names=dns_names,
        expected_ip_addresses=ip_addresses,
        now=now,
    )


def ensure_self_signed_certs(  # noqa: PLR0913
    ca_key_file: Path,
    ca_cert_file: Path,
    key_file: Path,
    cert_file: Path,
    *,
    dns_names: Sequence[str] = (),
    ip_addresses: Sequence[str | IPAddress] = (),
    common_name: str = "Pulsarity Webserver",
    ca_common_name: str = "Pulsarity Local CA",
    now: dt.datetime | None = None,
) -> bool:
    """Ensure a valid local CA and signed server certificate exist on disk.

    Reuses the existing CA and leaf certificate when both are valid, match their
    keys, and cover all expected SANs; otherwise regenerates only what is
    missing, invalid, or expiring.

    Args:
        ca_key_file: Path to the local CA private key PEM.
        ca_cert_file: Path to the local CA certificate PEM.
        key_file: Path to the server private key PEM.
        cert_file: Path to the server certificate PEM.
        dns_names: DNS SANs to include on the server certificate.
        ip_addresses: IP SANs to include on the server certificate.
        common_name: Common Name for the server certificate.
        ca_common_name: Common Name for the local CA certificate.
        now: Reference UTC timestamp (defaults to ``datetime.now(UTC)``).

    Returns:
        ``True`` if a new server certificate (or CA) was generated, ``False``
        if existing certificates were reused unchanged.
    """
    current_time = now if now is not None else dt.datetime.now(dt.UTC)
    existing_ca = _load_valid_ca(ca_key_file, ca_cert_file, current_time)
    ca_regenerated = existing_ca is None

    if existing_ca is None:
        ca_key, ca_cert = generate_local_ca(
            ca_key_file,
            ca_cert_file,
            common_name=ca_common_name,
            now=current_time,
        )
    else:
        ca_key, ca_cert = existing_ca

    if not ca_regenerated and _leaf_is_valid(
        key_file,
        cert_file,
        ca_cert,
        dns_names=dns_names,
        ip_addresses=ip_addresses,
        now=current_time,
    ):
        return False

    generate_server_cert(
        key_file,
        cert_file,
        ca_key=ca_key,
        ca_cert=ca_cert,
        dns_names=dns_names,
        ip_addresses=ip_addresses,
        common_name=common_name,
        now=current_time,
    )
    return True
