"""Global configurations."""

import asyncio
import datetime as dt
import ipaddress
import json
import logging
import math
import re
import secrets
from dataclasses import asdict, dataclass, field
from functools import lru_cache, partial
from pathlib import Path
from typing import Any, Final, Self

import anyio

import pulsarity._core.utils.logging as plogging

type IPNetwork = ipaddress.IPv4Network | ipaddress.IPv6Network

DEFAULT_CONFIG_FILE = Path("config.json")
_IPV4_MAPPED_PREFIX_LEN: Final[int] = 96
_MDNS_LABEL_MAX_LEN: Final[int] = 63
_INVALID_MDNS_CHARS_RE: Final[re.Pattern[str]] = re.compile(r"[^a-z0-9-]+")


logger = logging.getLogger(__name__)


@lru_cache(maxsize=16)
def _parse_trusted_proxies(entries: tuple[str, ...]) -> tuple[IPNetwork, ...]:
    """Parse and validate trusted reverse-proxy IP address or CIDR strings.

    Args:
        entries: Sequence of IPv4/IPv6 addresses or CIDR networks.

    Returns:
        Validated network objects with IPv4-mapped IPv6 ranges normalized to IPv4.

    Raises:
        TypeError: If any entry is not a string.
        ValueError: If any entry is empty or not a valid IP/CIDR literal.
    """
    networks: list[IPNetwork] = []

    for entry in entries:
        if not isinstance(entry, str):
            msg = f"Trusted proxy entry must be a string, got {type(entry).__name__}"
            raise TypeError(msg)

        stripped = entry.strip()

        if not stripped:
            msg = "Trusted proxy entry must not be empty"
            raise ValueError(msg)

        net: IPNetwork = ipaddress.ip_network(stripped, strict=False)

        if (
            isinstance(net, ipaddress.IPv6Network)
            and net.network_address.ipv4_mapped is not None
            and net.prefixlen >= _IPV4_MAPPED_PREFIX_LEN
        ):
            net = ipaddress.IPv4Network(
                (
                    net.network_address.ipv4_mapped,
                    net.prefixlen - _IPV4_MAPPED_PREFIX_LEN,
                ),
                strict=False,
            )

        networks.append(net)

    return tuple(networks)


def sanitize_mdns_hostname(name: str) -> str:
    """Normalize an arbitrary server or host name into a valid mDNS label.

    Strips any trailing ``.local`` or ``.local.`` suffix, lowercases, replaces
    disallowed characters with hyphens, trims leading/trailing hyphens, and
    truncates to the 63-octet DNS label limit.

    Args:
        name: Raw server or host name.

    Returns:
        A valid single-label mDNS hostname, defaulting to ``"pulsarity"`` when
        no valid characters remain.
    """
    cleaned = name.strip().lower()

    if cleaned.endswith(".local."):
        cleaned = cleaned[:-7]
    elif cleaned.endswith(".local"):
        cleaned = cleaned[:-6]

    cleaned = _INVALID_MDNS_CHARS_RE.sub("-", cleaned).strip("-")
    cleaned = cleaned[:_MDNS_LABEL_MAX_LEN].rstrip("-")

    return cleaned or "pulsarity"


def _parse_types(params: list[tuple[str, Any]]) -> dict[str, Any]:
    vals: dict[str, Any] = {}

    for key, val in params:
        if key.startswith("_"):
            continue
        if isinstance(val, Path):
            vals[key] = str(val)
        elif isinstance(val, dt.datetime):
            vals[key] = val.isoformat()
        else:
            vals[key] = val

    return vals


@dataclass
class _SecretsConfig:
    default_username: str = "admin"
    default_password: str = "pulsarity"  # noqa: S105
    secret_key: str = field(default_factory=partial(secrets.token_urlsafe, 32))


@dataclass
class _WebserverConfig:
    host: str = "127.0.0.1"
    """IP address or interface the webserver binds to."""
    port: int = 5000
    """TCP port the webserver listens on."""
    self_signed_certs: bool = False
    """Auto-generate and use a local CA and short-lived server TLS certificate."""
    key_file: Path | None = None
    """Path to the server TLS private key PEM file."""
    key_password: str | None = None
    """Optional passphrase decrypting ``key_file``."""
    cert_file: Path | None = None
    """Path to the server TLS certificate PEM file."""
    ca_key_file: Path | None = None
    """Path to the local CA private key when ``self_signed_certs`` is enabled."""
    ca_cert_file: Path | None = None
    """Path to the CA certificate PEM file."""
    origins: list[str] = field(default_factory=list)
    """Allowed CORS origin URLs."""
    trusted_proxies: list[str] = field(default_factory=list)
    """Trusted reverse-proxy IP addresses or CIDR networks."""

    def __post_init__(self):
        if not isinstance(self.self_signed_certs, bool):
            msg = "self_signed_certs must be a boolean"
            raise TypeError(msg)

        self.key_file = Path(self.key_file) if self.key_file is not None else None
        self.cert_file = Path(self.cert_file) if self.cert_file is not None else None
        self.ca_key_file = (
            Path(self.ca_key_file) if self.ca_key_file is not None else None
        )
        self.ca_cert_file = (
            Path(self.ca_cert_file) if self.ca_cert_file is not None else None
        )

        if not isinstance(self.trusted_proxies, list):
            msg = "trusted_proxies must be a list of IP or CIDR strings"
            raise TypeError(msg)

        _ = self.trusted_proxy_networks

    @property
    def using_ssl(self) -> bool:
        """Property defining if ssl is expected to be used."""
        return (
            self.key_file is not None and self.cert_file is not None
        ) or self.self_signed_certs

    def resolved_cert_paths(self) -> tuple[Path, Path, Path, Path]:
        """Return ``(ca_key, ca_cert, server_key, server_cert)`` file paths."""
        return (
            self.ca_key_file or Path("certs/ca.key"),
            self.ca_cert_file or Path("certs/ca.crt"),
            self.key_file or Path("certs/server.key"),
            self.cert_file or Path("certs/server.crt"),
        )

    @property
    def trusted_proxy_networks(self) -> tuple[IPNetwork, ...]:
        """Parsed IPv4/IPv6 networks for configured trusted reverse proxies."""
        return _parse_trusted_proxies(tuple(self.trusted_proxies))


@dataclass
class _MdnsConfig:
    """Configuration for mDNS server advertisement and device discovery."""

    enabled: bool = True
    """Enable mDNS advertisement and discovery."""
    hostname: str | None = None
    """Optional mDNS hostname override (defaults to sanitized server_name)."""
    advertise: bool = True
    """Advertise this Pulsarity server via mDNS when enabled."""

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            msg = "mdns.enabled must be a boolean"
            raise TypeError(msg)

        if not isinstance(self.advertise, bool):
            msg = "mdns.advertise must be a boolean"
            raise TypeError(msg)

        if self.hostname is not None:
            if not isinstance(self.hostname, str):
                msg = "mdns.hostname must be a string or None"
                raise TypeError(msg)

            stripped = self.hostname.strip()

            if not stripped:
                msg = "mdns.hostname must not be empty"
                raise ValueError(msg)

            self.hostname = stripped


@dataclass
class _GeneralConfig:
    server_name: str = "Pulsarity"
    debug: bool = False
    max_compute_workers: int = -1
    race_start_drift_warn_ms: float = 10.0
    """Warning threshold in milliseconds for race-start wakeup drift."""
    last_modified_time: dt.datetime = field(default_factory=dt.datetime.now)

    def __post_init__(self):
        if isinstance(self.last_modified_time, str):
            self.last_modified_time = dt.datetime.fromisoformat(self.last_modified_time)

        if isinstance(self.max_compute_workers, bool) or not isinstance(
            self.max_compute_workers, int
        ):
            msg = "max_compute_workers must be an integer"
            raise TypeError(msg)

        if self.max_compute_workers == 0 or self.max_compute_workers < -1:
            msg = "max_compute_workers must be -1 (auto) or >= 1"
            raise ValueError(msg)

        if isinstance(self.race_start_drift_warn_ms, bool) or not isinstance(
            self.race_start_drift_warn_ms, int | float
        ):
            msg = "race_start_drift_warn_ms must be a number"
            raise TypeError(msg)

        if (
            not math.isfinite(self.race_start_drift_warn_ms)
            or self.race_start_drift_warn_ms < 0.0
        ):
            msg = "race_start_drift_warn_ms must be a finite non-negative number"
            raise ValueError(msg)

        self.race_start_drift_warn_ms = float(self.race_start_drift_warn_ms)


@dataclass
class _PluginsConfig:
    """Configuration for external plugin runtime behavior and storage."""

    data_dir: Path = Path("plugins_data")
    """Root directory containing isolated per-plugin data folders."""

    def __post_init__(self) -> None:
        if isinstance(self.data_dir, str):
            if not self.data_dir.strip():
                msg = "plugins.data_dir must not be empty"
                raise ValueError(msg)

            self.data_dir = Path(self.data_dir)
        elif not isinstance(self.data_dir, Path):
            msg = (
                "plugins.data_dir must be a Path or string, "
                f"got {type(self.data_dir).__name__}"
            )
            raise TypeError(msg)


@dataclass
class PulsarityConfig:
    """The server configs."""

    secrets: _SecretsConfig = field(default_factory=_SecretsConfig)
    webserver: _WebserverConfig = field(default_factory=_WebserverConfig)
    mdns: _MdnsConfig = field(default_factory=_MdnsConfig)
    """mDNS discovery and advertisement settings."""
    plugins: _PluginsConfig = field(default_factory=_PluginsConfig)
    """External plugin runtime settings."""
    general: _GeneralConfig = field(default_factory=_GeneralConfig)
    _lock: asyncio.locks.Lock = field(default_factory=asyncio.locks.Lock, init=False)
    _from_save: bool = field(default=False, init=False)

    def __post_init__(self):
        if isinstance(self.secrets, dict):
            self.secrets = _SecretsConfig(**self.secrets)
        if isinstance(self.webserver, dict):
            self.webserver = _WebserverConfig(**self.webserver)
        if isinstance(self.mdns, dict):
            self.mdns = _MdnsConfig(**self.mdns)
        if isinstance(self.plugins, dict):
            self.plugins = _PluginsConfig(**self.plugins)
        if isinstance(self.general, dict):
            self.general = _GeneralConfig(**self.general)

    @property
    def mdns_hostname(self) -> str:
        """Sanitized single-label mDNS hostname for this server."""
        return sanitize_mdns_hostname(self.mdns.hostname or self.general.server_name)

    @classmethod
    def from_file(cls, filepath: Path) -> Self:
        """Loads a config from a filepath.

        :param filepath: The filepath to load the config from
        """
        try:
            with filepath.open("rb") as file:
                data = json.load(file)
                config = cls(**data)
                config.from_save = True
                return config

        except TypeError, ValueError:
            logger.exception("Invalid server config file. Using defaults.")
            return cls()

        except FileNotFoundError:
            logger.info("Config file not found. Creating default and file.")
            config_file = cls()
            config_file.write_config_to_file()
            return config_file

    @property
    def from_save(self) -> bool:
        """Status of the config file loading from a previous config file."""
        return self._from_save

    @from_save.setter
    def from_save(self, status: bool) -> None:
        """Status of the config file loading from a previous config file."""
        self._from_save = status

    def write_config_to_file(self, filepath: Path = DEFAULT_CONFIG_FILE) -> None:
        """Writes the current config to a file.

        :param filepath: The filepath to save the config to
        """
        self.general.last_modified_time = dt.datetime.now(tz=dt.UTC)

        with filepath.open("w", encoding="utf-8") as file:
            json.dump(asdict(self, dict_factory=_parse_types), file, indent=4)

    async def write_config_to_file_async(
        self,
        filepath: Path = DEFAULT_CONFIG_FILE,
    ) -> None:
        """Writes the current config to a file.

        :param filepath: The filepath to save the config to
        """
        async with self._lock:
            self.general.last_modified_time = dt.datetime.now(tz=dt.UTC)

            async with await anyio.open_file(filepath, "w", encoding="utf-8") as file:
                await file.write(
                    json.dumps(asdict(self, dict_factory=_parse_types), indent=4),
                )


def get_sqlite_config() -> dict[str, Any]:
    """Get the default database config for sqlite connections."""
    return {
        "system_db": {
            "engine": "tortoise.backends.sqlite",
            "credentials": {"file_path": "system.db"},
        },
        "event_db": {
            "engine": "tortoise.backends.sqlite",
            "credentials": {"file_path": "event.db"},
        },
    }


def generate_logging_config(debug: bool) -> dict[str, Any]:
    """Generate the logging configuration."""
    if debug:
        return plogging.generate_default_config("DEBUG")
    return plogging.generate_default_config("INFO")


config_manager = PulsarityConfig.from_file(DEFAULT_CONFIG_FILE)
