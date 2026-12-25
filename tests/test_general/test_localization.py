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
    """Ensure the default `en-us` localization pack exists and has valid entries."""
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
            assert key
            assert isinstance(value, str)
            assert value


@pytest.mark.parametrize("locale_key", get_language_packs())
def test_locale_pack_keys_exist_in_default_locale(locale_key: str) -> None:
    """Ensure every key in every locale pack is also defined in `en-us`."""
    default_pack = load_language_pack_sync(DEFAULT_LOCALE)
    assert default_pack is not None

    pack = load_language_pack_sync(locale_key)
    assert pack is not None, f"Failed to load localization pack '{locale_key}'"

    for section in SECTIONS:
        entries = pack[section]
        assert isinstance(entries, dict)
        for key, value in entries.items():
            assert isinstance(key, str)
            assert key
            assert isinstance(value, str)

        missing_in_default = sorted(
            set(entries.keys()) - set(default_pack[section].keys())
        )
        assert not missing_in_default, (
            f"Locale '{locale_key}' defines {section} keys missing from "
            f"'{DEFAULT_LOCALE}': {missing_in_default}"
        )


async def test_load_language_pack_async_valid_and_unknown() -> None:
    """Verify async loader returns data for known locales and None for unknown."""
    pack = await load_language_pack_async(DEFAULT_LOCALE)
    assert pack is not None
    assert pack["messages"]

    assert load_language_pack_sync("does-not-exist") is None
    assert await load_language_pack_async("does-not-exist") is None


async def test_load_language_pack_handles_invalid_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify sync and async loaders return None for malformed locale JSON."""
    (tmp_path / "broken.json").write_text("{not valid json", encoding="utf-8")
    monkeypatch.setattr(pulsarity_localization, "_LOCALS_PATH", tmp_path)
    monkeypatch.setattr(pulsarity_localization, "_LANGUAGES", ["broken"])

    assert load_language_pack_sync("broken") is None
    assert await load_language_pack_async("broken") is None
