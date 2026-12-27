"""Tests for localization pack schema and default locale coverage."""

from typing import TYPE_CHECKING

import pulsarity_localization
import pytest
from pulsarity_localization import (
    get_language_packs,
    load_language_pack_async,
    load_language_pack_sync,
)

if TYPE_CHECKING:
    from pathlib import Path

DEFAULT_LOCALE = "en-us"
SECTIONS = ("messages", "pluralization")


def test_default_locale_pack_exists_and_is_valid() -> None:
    """Default `en-us` localization pack exists and has non-empty string entries."""
    assert DEFAULT_LOCALE in get_language_packs()

    pack = load_language_pack_sync(DEFAULT_LOCALE)
    assert pack is not None

    for section in SECTIONS:
        entries = pack[section]
        assert isinstance(entries, dict)
        assert entries, (
            f"Default locale '{DEFAULT_LOCALE}' section '{section}' is empty"
        )
        for key, value in entries.items():
            assert isinstance(key, str)
            assert key != "", f"Invalid empty key in '{DEFAULT_LOCALE}.{section}'"
            assert isinstance(value, str)
            assert value != "", (
                f"Invalid empty value for '{DEFAULT_LOCALE}.{section}.{key}'"
            )


@pytest.mark.parametrize(
    "locale_key",
    [pytest.param(locale, id=locale) for locale in get_language_packs()],
)
def test_locale_pack_keys_exist_in_default_locale(locale_key: str) -> None:
    """Every key in every locale pack is also defined in `en-us`."""
    default_pack = load_language_pack_sync(DEFAULT_LOCALE)
    assert default_pack is not None

    pack = load_language_pack_sync(locale_key)
    assert pack is not None, f"Failed to load localization pack '{locale_key}'"

    for section in SECTIONS:
        entries = pack[section]
        assert isinstance(entries, dict)
        for key, value in entries.items():
            assert isinstance(key, str)
            assert key != "", f"Invalid empty key in '{locale_key}.{section}'"
            assert isinstance(value, str)
            assert value != "", (
                f"Invalid empty value for '{locale_key}.{section}.{key}'"
            )

        missing_in_default = sorted(
            set(entries.keys()) - set(default_pack[section].keys())
        )
        assert not missing_in_default, (
            f"Locale '{locale_key}' defines {section} keys missing from "
            f"'{DEFAULT_LOCALE}': {missing_in_default}"
        )


async def test_load_language_pack_async_matches_sync() -> None:
    """Async loader returns the same localization pack as the sync loader."""
    sync_pack = load_language_pack_sync(DEFAULT_LOCALE)
    async_pack = await load_language_pack_async(DEFAULT_LOCALE)

    assert async_pack is not None
    assert async_pack == sync_pack


@pytest.mark.parametrize(
    "unknown_locale",
    [
        pytest.param("does-not-exist", id="unknown-code"),
        pytest.param("", id="empty-string"),
        pytest.param("../en-us", id="path-traversal"),
    ],
)
async def test_load_language_pack_unknown_returns_none(unknown_locale: str) -> None:
    """Sync and async loaders return None for unknown or invalid locale names."""
    assert load_language_pack_sync(unknown_locale) is None
    assert await load_language_pack_async(unknown_locale) is None


def test_load_language_pack_sync_handles_invalid_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sync loader returns None for malformed locale JSON."""
    (tmp_path / "broken.json").write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(pulsarity_localization, "_LOCALS_PATH", tmp_path)
    monkeypatch.setattr(pulsarity_localization, "_LANGUAGES", ["broken"])

    assert load_language_pack_sync("broken") is None


async def test_load_language_pack_async_handles_invalid_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Async loader returns None for malformed locale JSON."""
    (tmp_path / "broken.json").write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(pulsarity_localization, "_LOCALS_PATH", tmp_path)
    monkeypatch.setattr(pulsarity_localization, "_LANGUAGES", ["broken"])

    assert await load_language_pack_async("broken") is None
