"""Runtime localization registry and plugin translation registration."""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Final, final

import pulsarity_localization

from pulsarity._core import ctx

if TYPE_CHECKING:
    from pulsarity_localization import LocalizationData

DEFAULT_LOCALE: Final[str] = "en-us"
_IDENTIFIER_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9_-]{1,64}$")
_LOCALE_RE: Final[re.Pattern[str]] = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_PACK_SECTIONS: Final[frozenset[str]] = frozenset({"messages", "pluralization"})


def normalize_locale_key(locale: str) -> str:
    """Normalize and validate a locale identifier.

    Converts underscores to hyphens and lowercases the string so Python
    keyword arguments (such as ``es_es``) map to ``"es-es"``.

    Args:
        locale: Candidate locale identifier.

    Returns:
        Normalized lowercase hyphen-delimited locale key.

    Raises:
        ValueError: If ``locale`` is not a valid locale identifier.
    """
    if not isinstance(locale, str):
        msg = "Locale key must be a string"
        raise TypeError(msg)

    normalized = locale.lower().replace("_", "-")

    if not _LOCALE_RE.fullmatch(normalized):
        msg = (
            f"Invalid locale key '{locale}'; expected lowercase alphanumeric "
            "segments separated by '-' or '_'"
        )
        raise ValueError(msg)

    return normalized


def validate_namespace(namespace: str) -> str:
    """Validate a plugin localization namespace.

    Args:
        namespace: Plugin localization namespace.

    Returns:
        The validated namespace string.

    Raises:
        ValueError: If ``namespace`` does not match ``[a-z0-9_-]{1,64}``.
    """
    if not isinstance(namespace, str) or not _IDENTIFIER_RE.fullmatch(namespace):
        msg = (
            "Localization namespace must be 1-64 characters using only "
            "lowercase letters, digits, '_', or '-'"
        )
        raise ValueError(msg)

    return namespace


def validate_local_key(key: str) -> str:
    """Validate an un-namespaced localization key within a pack.

    Args:
        key: Local message or pluralization key.

    Returns:
        The validated local key string.

    Raises:
        ValueError: If ``key`` does not match ``[a-z0-9_-]{1,64}``.
    """
    if not isinstance(key, str) or not _IDENTIFIER_RE.fullmatch(key):
        msg = (
            "Localization key must be 1-64 characters using only "
            "lowercase letters, digits, '_', or '-'"
        )
        raise ValueError(msg)

    return key


@dataclass(frozen=True, slots=True)
class LocalizationKey:
    """Validated reference to a core or plugin-namespaced localization key."""

    key: str
    """Local message or pluralization key."""

    namespace: str | None = None
    """Optional plugin namespace (`None` for core localization keys)."""

    def __post_init__(self) -> None:
        """Validate `key` and optional `namespace` on construction."""
        validate_local_key(self.key)

        if self.namespace is not None:
            validate_namespace(self.namespace)

    @property
    def qualified(self) -> str:
        """Return the wire-format key (`'key'` or `'namespace:key'`)."""
        if self.namespace is None:
            return self.key

        return f"{self.namespace}:{self.key}"


@dataclass(frozen=True, slots=True)
class LocalizationNamespace:
    """Handle for constructing validated `LocalizationKey`s in a namespace."""

    namespace: str
    """Validated plugin localization namespace."""

    def __post_init__(self) -> None:
        """Validate `namespace` on construction."""
        validate_namespace(self.namespace)

    def key(self, key: str) -> LocalizationKey:
        """Build a `LocalizationKey` scoped to this namespace.

        Args:
            key: Local message or pluralization key within this namespace.

        Returns:
            A validated `LocalizationKey` bound to this namespace.
        """
        return LocalizationKey(key, self.namespace)


@dataclass(frozen=True, slots=True, kw_only=True)
class LocalizationPack:
    """Collection of localization strings for a single locale."""

    messages: Mapping[str, str] = field(default_factory=dict)
    """Mapping of local message keys to localized display strings."""

    pluralization: Mapping[str, str] = field(default_factory=dict)
    """Mapping of local pluralization keys to plural template strings."""


def _validate_section_entries(
    entries: object,
    *,
    locale: str,
    section: str,
) -> dict[str, str]:
    """Validate and copy a single localization section mapping."""
    if not isinstance(entries, Mapping):
        msg = f"Localization '{locale}.{section}' must be a mapping"
        raise TypeError(msg)

    validated: dict[str, str] = {}

    for raw_key, raw_value in entries.items():
        key = validate_local_key(raw_key)

        if not isinstance(raw_value, str) or not raw_value.strip():
            msg = (
                f"Localization value for '{locale}.{section}.{key}' "
                "must be a non-empty string"
            )
            raise ValueError(msg)

        validated[key] = raw_value

    return validated


def _validate_pack(
    pack: object,
    *,
    locale: str,
) -> tuple[dict[str, str], dict[str, str]]:
    """Validate a `LocalizationPack` instance and return copied section dicts."""
    if not isinstance(pack, LocalizationPack):
        msg = f"Localization pack for '{locale}' must be a LocalizationPack instance"
        raise TypeError(msg)

    messages = _validate_section_entries(
        pack.messages,
        locale=locale,
        section="messages",
    )
    pluralization = _validate_section_entries(
        pack.pluralization,
        locale=locale,
        section="pluralization",
    )
    return messages, pluralization


def _parse_json_pack(file_path: Path) -> LocalizationPack:
    """Read and parse a `<locale>.json` file into a `LocalizationPack`."""
    try:
        raw_text = file_path.read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        msg = f"Invalid JSON in localization file '{file_path}'"
        raise ValueError(msg) from exc

    if not isinstance(parsed, dict):
        msg = f"Localization file '{file_path}' must contain a JSON object"
        raise TypeError(msg)

    unknown_sections = set(parsed.keys()) - _PACK_SECTIONS

    if unknown_sections:
        joined = ", ".join(sorted(unknown_sections))
        msg = f"Localization file '{file_path}' contains unknown sections: {joined}"
        raise ValueError(msg)

    return LocalizationPack(
        messages=parsed.get("messages", {}),
        pluralization=parsed.get("pluralization", {}),
    )


@final
class LocalizationRegistry:
    """Thread-safe runtime registry for plugin localization packs."""

    __slots__ = ("_cache", "_lock", "_messages", "_pluralization")

    def __init__(self) -> None:
        """Initialize an empty localization registry."""
        self._lock = threading.RLock()
        self._messages: dict[str, dict[str, str]] = {}
        self._pluralization: dict[str, dict[str, str]] = {}
        self._cache: dict[str, LocalizationData] = {}

    def _validate_en_us_collisions(
        self,
        namespace: str,
        en_us_sections: tuple[dict[str, str], dict[str, str]],
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Ensure incoming `en-us` keys do not collide with existing entries."""
        qualified_msgs = {
            f"{namespace}:{key}": val for key, val in en_us_sections[0].items()
        }
        qualified_plurals = {
            f"{namespace}:{key}": val for key, val in en_us_sections[1].items()
        }

        existing_msgs = self._messages.get(DEFAULT_LOCALE, {})
        existing_plurals = self._pluralization.get(DEFAULT_LOCALE, {})

        for qkey in qualified_msgs:
            if qkey in existing_msgs:
                msg = (
                    f"Duplicate localization message key '{qkey}' "
                    f"for '{DEFAULT_LOCALE}'"
                )
                raise ValueError(msg)

        for qkey in qualified_plurals:
            if qkey in existing_plurals:
                msg = (
                    f"Duplicate localization pluralization key '{qkey}' "
                    f"for '{DEFAULT_LOCALE}'"
                )
                raise ValueError(msg)

        return qualified_msgs, qualified_plurals

    def _validate_other_locale(
        self,
        namespace: str,
        locale: str,
        sections: tuple[dict[str, str], dict[str, str]],
        en_us_msg_keys: set[str],
        en_us_plural_keys: set[str],
    ) -> tuple[dict[str, str], dict[str, str]]:
        """Validate a secondary locale's keys against `en-us` and existing entries."""
        qualified_msgs = {f"{namespace}:{key}": val for key, val in sections[0].items()}
        qualified_plurals = {
            f"{namespace}:{key}": val for key, val in sections[1].items()
        }

        existing_msgs = self._messages.get(locale, {})
        existing_plurals = self._pluralization.get(locale, {})

        for qkey in qualified_msgs:
            if qkey not in en_us_msg_keys:
                msg = (
                    f"Localization message key '{qkey}' for '{locale}' "
                    f"must also be defined in '{DEFAULT_LOCALE}'"
                )
                raise ValueError(msg)

            if qkey in existing_msgs:
                msg = f"Duplicate localization message key '{qkey}' for '{locale}'"
                raise ValueError(msg)

        for qkey in qualified_plurals:
            if qkey not in en_us_plural_keys:
                msg = (
                    f"Localization pluralization key '{qkey}' for '{locale}' "
                    f"must also be defined in '{DEFAULT_LOCALE}'"
                )
                raise ValueError(msg)

            if qkey in existing_plurals:
                msg = (
                    f"Duplicate localization pluralization key '{qkey}' for '{locale}'"
                )
                raise ValueError(msg)

        return qualified_msgs, qualified_plurals

    def _register_validated_packs(
        self,
        namespace: str,
        en_us: tuple[dict[str, str], dict[str, str]],
        other_locales: Mapping[str, tuple[dict[str, str], dict[str, str]]],
    ) -> None:
        """Atomically validate and store `en-us` and secondary locale packs."""
        with self._lock:
            qualified_en_msgs, qualified_en_plurals = self._validate_en_us_collisions(
                namespace, en_us
            )

            prefix = f"{namespace}:"
            existing_en_msgs = self._messages.get(DEFAULT_LOCALE, {})
            existing_en_plurals = self._pluralization.get(DEFAULT_LOCALE, {})

            en_us_msg_keys = {
                k for k in existing_en_msgs if k.startswith(prefix)
            } | set(qualified_en_msgs.keys())
            en_us_plural_keys = {
                k for k in existing_en_plurals if k.startswith(prefix)
            } | set(qualified_en_plurals.keys())

            staged: dict[str, tuple[dict[str, str], dict[str, str]]] = {
                DEFAULT_LOCALE: (qualified_en_msgs, qualified_en_plurals),
            }

            for locale, sections in other_locales.items():
                staged[locale] = self._validate_other_locale(
                    namespace,
                    locale,
                    sections,
                    en_us_msg_keys,
                    en_us_plural_keys,
                )

            for locale, (msgs, plurals) in staged.items():
                if msgs:
                    self._messages.setdefault(locale, {}).update(msgs)

                if plurals:
                    self._pluralization.setdefault(locale, {}).update(plurals)

            self._cache.clear()

    def register_localizations(
        self,
        namespace: str,
        *,
        en_us: LocalizationPack,
        **locales: LocalizationPack,
    ) -> LocalizationNamespace:
        """Register programmatic localization packs under `namespace`.

        Args:
            namespace: Unique plugin localization namespace.
            en_us: Required default/fallback ``en-us`` localization pack.
            **locales: Additional locale packs keyed by locale identifier
                (underscores are normalized to hyphens, e.g. ``es_es`` -> ``"es-es"``).

        Returns:
            A `LocalizationNamespace` handle for constructing `LocalizationKey`s.

        Raises:
            TypeError: If any pack is not a `LocalizationPack` or its sections are
                not mappings.
            ValueError: If `namespace`, locale keys, keys, or values are invalid,
                keys collide, or secondary locales define keys missing in ``en-us``.
        """
        valid_ns = validate_namespace(namespace)
        validated_en_us = _validate_pack(en_us, locale=DEFAULT_LOCALE)
        validated_others: dict[str, tuple[dict[str, str], dict[str, str]]] = {}

        for raw_locale, pack in locales.items():
            locale = normalize_locale_key(raw_locale)

            if locale == DEFAULT_LOCALE:
                msg = f"Duplicate '{DEFAULT_LOCALE}' localization pack provided"
                raise ValueError(msg)

            if locale in validated_others:
                msg = f"Duplicate localization pack for locale '{locale}'"
                raise ValueError(msg)

            validated_others[locale] = _validate_pack(pack, locale=locale)

        self._register_validated_packs(valid_ns, validated_en_us, validated_others)
        return LocalizationNamespace(valid_ns)

    def register_localization_dir(
        self,
        namespace: str,
        directory: Path | str,
    ) -> LocalizationNamespace:
        """Load and register `<locale>.json` localization files from `directory`.

        Args:
            namespace: Unique plugin localization namespace.
            directory: Path to directory containing ``en-us.json`` and optional
                additional ``<locale>.json`` files.

        Returns:
            A `LocalizationNamespace` handle for constructing `LocalizationKey`s.

        Raises:
            FileNotFoundError: If `directory` or ``en-us.json`` does not exist.
            NotADirectoryError: If `directory` is not a directory.
            TypeError: If parsed pack sections are not mappings.
            ValueError: If any filename, JSON structure, key, or value is invalid,
                keys collide, or secondary locales define keys missing in ``en-us``.
        """
        valid_ns = validate_namespace(namespace)
        dir_path = Path(directory)

        if not dir_path.exists():
            msg = f"Localization directory does not exist: '{dir_path}'"
            raise FileNotFoundError(msg)

        if not dir_path.is_dir():
            msg = f"Localization path is not a directory: '{dir_path}'"
            raise NotADirectoryError(msg)

        packs_by_locale: dict[str, tuple[dict[str, str], dict[str, str]]] = {}

        for file_path in sorted(dir_path.glob("*.json")):
            locale = normalize_locale_key(file_path.stem)

            if locale in packs_by_locale:
                msg = (
                    f"Duplicate localization file for locale '{locale}' in '{dir_path}'"
                )
                raise ValueError(msg)

            pack = _parse_json_pack(file_path)
            packs_by_locale[locale] = _validate_pack(pack, locale=locale)

        if DEFAULT_LOCALE not in packs_by_locale:
            msg = f"Required '{DEFAULT_LOCALE}.json' file missing in '{dir_path}'"
            raise FileNotFoundError(msg)

        en_us_sections = packs_by_locale.pop(DEFAULT_LOCALE)
        self._register_validated_packs(valid_ns, en_us_sections, packs_by_locale)
        return LocalizationNamespace(valid_ns)

    def _merge_with_core(
        self,
        locale: str,
        core_pack: LocalizationData,
    ) -> LocalizationData:
        """Merge a loaded core pack with plugin translations under `_lock`."""
        with self._lock:
            merged: LocalizationData = {
                "messages": {
                    **core_pack["messages"],
                    **self._messages.get(locale, {}),
                },
                "pluralization": {
                    **core_pack["pluralization"],
                    **self._pluralization.get(locale, {}),
                },
            }
            self._cache[locale] = merged
            return merged

    async def get_pack_async(self, locale: str) -> LocalizationData | None:
        """Return the merged core and plugin localization pack asynchronously.

        Args:
            locale: Locale key to load.

        Returns:
            Merged `LocalizationData` or ``None`` if no core pack exists for
            ``locale``.
        """
        with self._lock:
            cached = self._cache.get(locale)

        if cached is not None:
            return cached

        core_pack = await pulsarity_localization.load_language_pack_async(locale)

        if core_pack is None:
            return None

        return self._merge_with_core(locale, core_pack)

    def get_pack_sync(self, locale: str) -> LocalizationData | None:
        """Return the merged core and plugin localization pack synchronously.

        Args:
            locale: Locale key to load.

        Returns:
            Merged `LocalizationData` or ``None`` if no core pack exists for
            ``locale``.
        """
        with self._lock:
            cached = self._cache.get(locale)

        if cached is not None:
            return cached

        core_pack = pulsarity_localization.load_language_pack_sync(locale)

        if core_pack is None:
            return None

        return self._merge_with_core(locale, core_pack)

    def resolve_default_message(
        self,
        key: LocalizationKey | str,
        *,
        fallback: str,
    ) -> str:
        """Resolve a message key against the default ``en-us`` pack.

        Args:
            key: `LocalizationKey` or qualified localization key string.
            fallback: Value returned if ``key`` is not registered in ``en-us``.

        Returns:
            The resolved English display string, or ``fallback`` when missing.
        """
        pack = self.get_pack_sync(DEFAULT_LOCALE)

        if pack is None:
            return fallback

        lookup = key.qualified if isinstance(key, LocalizationKey) else key
        return pack["messages"].get(lookup, fallback)

    def has_default_message(self, key: LocalizationKey | str) -> bool:
        """Return whether ``key`` exists in the default ``en-us`` message table.

        Args:
            key: `LocalizationKey` or qualified localization key string.

        Returns:
            ``True`` if ``key`` is defined in ``en-us`` messages.
        """
        pack = self.get_pack_sync(DEFAULT_LOCALE)

        if pack is None:
            return False

        lookup = key.qualified if isinstance(key, LocalizationKey) else key
        return lookup in pack["messages"]

    def has_plugin_registrations(self) -> bool:
        """Return whether any plugin localization packs have been registered."""
        with self._lock:
            return bool(self._messages or self._pluralization)

    def clear(self) -> None:
        """Clear all registered plugin localizations and cached merged packs."""
        with self._lock:
            self._messages.clear()
            self._pluralization.clear()
            self._cache.clear()


def register_localizations(
    namespace: str,
    *,
    en_us: LocalizationPack,
    **locales: LocalizationPack,
) -> LocalizationNamespace:
    """Register programmatic localization packs for a plugin namespace.

    Args:
        namespace: Unique plugin localization namespace.
        en_us: Required default/fallback ``en-us`` localization pack.
        **locales: Additional locale packs keyed by locale identifier
            (underscores are normalized to hyphens, e.g. ``es_es`` -> ``"es-es"``).

    Returns:
        A `LocalizationNamespace` handle for constructing `LocalizationKey`s.
    """
    return ctx.localization_registry.register_localizations(
        namespace,
        en_us=en_us,
        **locales,
    )


def register_localization_dir(
    namespace: str,
    directory: Path | str,
) -> LocalizationNamespace:
    """Register JSON localization files from a directory for a plugin namespace.

    Args:
        namespace: Unique plugin localization namespace.
        directory: Directory containing ``en-us.json`` and optional additional
            ``<locale>.json`` files.

    Returns:
        A `LocalizationNamespace` handle for constructing `LocalizationKey`s.
    """
    return ctx.localization_registry.register_localization_dir(namespace, directory)
