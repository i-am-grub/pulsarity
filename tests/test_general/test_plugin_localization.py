"""Tests for plugin localization registration, merging, caching, and warnings."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, ClassVar

import pytest
from pulsarity._core import ctx
from pulsarity._core._protobuf import http_pb2
from pulsarity._core.localization import (
    DEFAULT_LOCALE,
    LocalizationKey,
    LocalizationNamespace,
    LocalizationPack,
    LocalizationRegistry,
    normalize_locale_key,
    validate_local_key,
    validate_namespace,
)
from pulsarity._core.webserver._status_codes import HTTPStatusCodes
from pulsarity._core.webserver.application import _warn_missing_localization_keys
from pulsarity._native.rulesets.fastest_consec import FastestConsecRuleset
from pulsarity._native.rulesets.fastest_lap import FastestLapRuleset
from pulsarity._native.rulesets.first_to_lap import FirstToLapRuleset
from pulsarity._native.rulesets.most_laps import MostLapsRuleset
from pulsarity._native.rulesets.most_progress import MostProgressRuleset
from pulsarity._native.timers.sinusoidal_timer import SinusoidalMockTimer
from pulsarity.api.localization import (
    LocalizationKey as ApiLocalizationKey,
)
from pulsarity.api.localization import (
    LocalizationNamespace as ApiLocalizationNamespace,
)
from pulsarity.api.localization import (
    LocalizationPack as ApiLocalizationPack,
)
from pulsarity.api.localization import (
    register_localization_dir,
    register_localizations,
)
from pulsarity.api.ruleset import (
    RulesetMeta,
    SafeRaceFormat,
    SlotResult,
    register_ruleset,
)
from pulsarity.api.timing import (
    ConnectionStatus,
    EmptyConfig,
    EmptyNodeSettings,
    EmptyTimerSettings,
    TimerEmitter,
    TimerMeta,
    register_timer,
)
from pulsarity_localization import load_language_pack_sync

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence
    from pathlib import Path

    from httpx2 import AsyncClient
    from pulsarity.api.ruleset import FullLapData, RulesetCustomFields


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param("en-us", "en-us", id="already-normalized"),
        pytest.param("en_us", "en-us", id="underscore-to-hyphen"),
        pytest.param("ES_ES", "es-es", id="uppercase-and-underscore"),
        pytest.param("fr", "fr", id="single-segment"),
        pytest.param("zh_hans_cn", "zh-hans-cn", id="multi-segment"),
    ],
)
def test_normalize_locale_key_valid(raw: str, expected: str) -> None:
    """Valid locale strings are lowercased with underscores mapped to hyphens."""
    assert normalize_locale_key(raw) == expected


@pytest.mark.parametrize(
    "bad_locale",
    [
        pytest.param("", id="empty"),
        pytest.param("   ", id="whitespace"),
        pytest.param("-en", id="leading-hyphen"),
        pytest.param("en-", id="trailing-hyphen"),
        pytest.param("en--us", id="double-hyphen"),
        pytest.param("en.us", id="dot"),
    ],
)
def test_normalize_locale_key_invalid(bad_locale: str) -> None:
    """Invalid locale identifiers raise ValueError."""
    with pytest.raises(ValueError, match=r"[Ll]ocale"):
        normalize_locale_key(bad_locale)


def test_normalize_locale_key_non_string_raises_type_error() -> None:
    """Non-string locale identifiers raise TypeError."""
    with pytest.raises(TypeError, match="Locale"):
        normalize_locale_key(123)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]


@pytest.mark.parametrize(
    "valid_id",
    [
        pytest.param("my_plugin", id="underscore"),
        pytest.param("my-plugin-1", id="hyphen-and-digit"),
        pytest.param("a" * 64, id="max-length-64"),
    ],
)
def test_validate_namespace_and_local_key_valid(valid_id: str) -> None:
    """Valid identifiers pass both namespace and local key validation."""
    assert validate_namespace(valid_id) == valid_id
    assert validate_local_key(valid_id) == valid_id


@pytest.mark.parametrize(
    "bad_id",
    [
        pytest.param("", id="empty"),
        pytest.param("has.dot", id="dot"),
        pytest.param("has:colon", id="colon"),
        pytest.param("Upper", id="uppercase"),
        pytest.param("has space", id="space"),
        pytest.param("a" * 65, id="too-long"),
        pytest.param(None, id="none"),
    ],
)
def test_validate_namespace_and_local_key_invalid(bad_id: object) -> None:
    """Invalid identifiers raise ValueError for both namespace and local key."""
    with pytest.raises(ValueError, match="namespace"):
        validate_namespace(bad_id)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]

    with pytest.raises(ValueError, match="Localization key"):
        validate_local_key(bad_id)  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]


def test_localization_key_and_namespace_contracts() -> None:
    """LocalizationKey and LocalizationNamespace validate inputs and format keys."""
    assert ApiLocalizationKey is LocalizationKey
    assert ApiLocalizationNamespace is LocalizationNamespace

    core_key = LocalizationKey("ruleset_most_laps_name")
    assert core_key.qualified == "ruleset_most_laps_name"

    ns = LocalizationNamespace("my_plugin")
    plugin_key = ns.key("timer_name")
    assert plugin_key == LocalizationKey("timer_name", "my_plugin")
    assert plugin_key.qualified == "my_plugin:timer_name"

    with pytest.raises(ValueError, match="Localization key"):
        LocalizationKey("bad.key")

    with pytest.raises(ValueError, match="namespace"):
        LocalizationKey("good_key", "bad.ns")

    with pytest.raises(ValueError, match="namespace"):
        LocalizationNamespace("bad:ns")


def test_register_localizations_and_merge_sync_and_async() -> None:
    """Programmatic registration returns namespace handle, merges, and invalidates."""
    assert ApiLocalizationPack is LocalizationPack

    l10n = register_localizations(
        "demo_plugin",
        en_us=LocalizationPack(
            messages={"timer_name": "Demo Timer", "extra": "Extra"},
            pluralization={"lap": "no laps | 1 lap | {n} laps"},
        ),
        es_es=LocalizationPack(
            messages={"timer_name": "Temporizador Demo"},
            pluralization={"lap": "sin vueltas | 1 vuelta | {n} vueltas"},
        ),
    )
    assert l10n == LocalizationNamespace("demo_plugin")

    en_pack = ctx.localization_registry.get_pack_sync(DEFAULT_LOCALE)
    assert en_pack is not None
    assert en_pack["messages"]["demo_plugin:timer_name"] == "Demo Timer"
    assert en_pack["messages"]["overview"] == "overview"
    assert en_pack["pluralization"]["demo_plugin:lap"] == "no laps | 1 lap | {n} laps"

    # Second call for same namespace with non-colliding keys succeeds and clears cache.
    register_localizations(
        "demo_plugin",
        en_us=LocalizationPack(messages={"second_name": "Second"}),
        es_es=LocalizationPack(messages={"extra": "Extra ES"}),
    )

    # Pluralization-only registration (empty messages) leaves messages untouched.
    register_localizations(
        "plural_only",
        en_us=LocalizationPack(pluralization={"heat": "no heats | 1 heat | {n} heats"}),
    )

    refreshed = ctx.localization_registry.get_pack_sync(DEFAULT_LOCALE)
    assert refreshed is not None
    assert refreshed["messages"]["demo_plugin:second_name"] == "Second"
    assert ctx.localization_registry.has_default_message(l10n.key("timer_name"))
    assert not ctx.localization_registry.has_default_message(l10n.key("missing"))
    assert (
        ctx.localization_registry.resolve_default_message(
            l10n.key("timer_name"), fallback="fallback"
        )
        == "Demo Timer"
    )
    assert (
        ctx.localization_registry.resolve_default_message(
            "demo_plugin:missing", fallback="fallback"
        )
        == "fallback"
    )


def test_register_localizations_validation_and_atomicity() -> None:
    """Invalid packs, collisions, or missing en-us keys fail atomically."""
    registry = LocalizationRegistry()

    with pytest.raises(TypeError, match="LocalizationPack"):
        registry.register_localizations("p1", en_us={"messages": {}})  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]

    with pytest.raises(TypeError, match="must be a mapping"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages="not-a-dict"),  # type: ignore[arg-type]  # ty: ignore[invalid-argument-type]
        )

    with pytest.raises(ValueError, match="non-empty string"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"blank": "   "}),
        )

    with pytest.raises(ValueError, match="Duplicate 'en-us'"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"a": "A"}),
            EN_US=LocalizationPack(messages={"a": "A2"}),
        )

    with pytest.raises(
        ValueError, match="Duplicate localization pack for locale 'es-es'"
    ):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"a": "A"}),
            es_es=LocalizationPack(messages={"a": "A"}),
            ES_ES=LocalizationPack(messages={"a": "A2"}),
        )

    # Secondary locale defines message missing from en-us -> rejected atomically.
    with pytest.raises(ValueError, match="must also be defined in 'en-us'"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"a": "A"}),
            fr=LocalizationPack(messages={"a": "A", "only_fr": "Oui"}),
        )
    assert not registry.has_default_message("p1:a")

    # Secondary locale defines pluralization missing from en-us -> rejected atomically.
    with pytest.raises(ValueError, match="must also be defined in 'en-us'"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"a": "A"}),
            fr=LocalizationPack(pluralization={"only_fr": "1 | {n}"}),
        )
    assert not registry.has_default_message("p1:a")

    # Register valid baseline, then verify duplicate key rejections.
    registry.register_localizations(
        "p1",
        en_us=LocalizationPack(
            messages={"a": "A"},
            pluralization={"count": "0 | 1 | {n}"},
        ),
        fr=LocalizationPack(
            messages={"a": "A FR"},
            pluralization={"count": "0 | 1 | {n}"},
        ),
    )

    with pytest.raises(ValueError, match="Duplicate localization message key"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"a": "Duplicate"}),
        )

    with pytest.raises(ValueError, match="Duplicate localization pluralization key"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(pluralization={"count": "Dup"}),
        )

    with pytest.raises(ValueError, match="Duplicate localization message key"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"b": "B"}),
            fr=LocalizationPack(messages={"a": "Dup FR"}),
        )

    with pytest.raises(ValueError, match="Duplicate localization pluralization key"):
        registry.register_localizations(
            "p1",
            en_us=LocalizationPack(messages={"b": "B"}),
            fr=LocalizationPack(pluralization={"count": "Dup FR"}),
        )


def test_register_localization_dir_valid_and_errors(tmp_path: Path) -> None:
    """Directory loader reads JSON packs, enforces en-us, and rejects bad inputs."""
    valid_dir = tmp_path / "valid"
    valid_dir.mkdir()
    (valid_dir / "en-us.json").write_text(
        json.dumps({"messages": {"hello": "Hello"}, "pluralization": {"n": "1 | {n}"}}),
        encoding="utf-8",
    )
    (valid_dir / "es_es.json").write_text(
        json.dumps({"messages": {"hello": "Hola"}}),
        encoding="utf-8",
    )

    dir_l10n = register_localization_dir("dir_plugin", valid_dir)
    assert dir_l10n == LocalizationNamespace("dir_plugin")
    assert (
        ctx.localization_registry.resolve_default_message(
            dir_l10n.key("hello"), fallback=""
        )
        == "Hello"
    )

    with pytest.raises(FileNotFoundError, match="does not exist"):
        register_localization_dir("dir_plugin", tmp_path / "missing")

    not_a_dir = tmp_path / "file.txt"
    not_a_dir.write_text("hi", encoding="utf-8")
    with pytest.raises(NotADirectoryError, match="not a directory"):
        register_localization_dir("dir_plugin", not_a_dir)

    no_en = tmp_path / "no_en"
    no_en.mkdir()
    (no_en / "fr.json").write_text(
        json.dumps({"messages": {"a": "A"}}), encoding="utf-8"
    )
    with pytest.raises(FileNotFoundError, match=r"en-us\.json"):
        register_localization_dir("dir_plugin2", no_en)

    bad_json = tmp_path / "bad_json"
    bad_json.mkdir()
    (bad_json / "en-us.json").write_text("{broken", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid JSON"):
        register_localization_dir("dir_plugin2", bad_json)

    non_obj = tmp_path / "non_obj"
    non_obj.mkdir()
    (non_obj / "en-us.json").write_text("[]", encoding="utf-8")
    with pytest.raises(TypeError, match="JSON object"):
        register_localization_dir("dir_plugin2", non_obj)

    bad_section = tmp_path / "bad_section"
    bad_section.mkdir()
    (bad_section / "en-us.json").write_text(
        json.dumps({"messages": {"a": "A"}, "extra": {}}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="unknown sections"):
        register_localization_dir("dir_plugin2", bad_section)

    dup_locale_files = tmp_path / "dup_files"
    dup_locale_files.mkdir()
    (dup_locale_files / "en-us.json").write_text(
        json.dumps({"messages": {"a": "A"}}), encoding="utf-8"
    )
    (dup_locale_files / "en_us.json").write_text(
        json.dumps({"messages": {"b": "B"}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="Duplicate localization file"):
        register_localization_dir("dir_plugin2", dup_locale_files)


async def test_localization_pack_route_merges_and_invalidates_cache(
    client: AsyncClient,
) -> None:
    """GET /localization-pack/{key} merges core + plugin packs and invalidates cache."""
    resp_before = await client.get(f"/localization-pack/{DEFAULT_LOCALE}")
    assert resp_before.status_code == HTTPStatusCodes.OK
    pack_before = http_pb2.LocalizationData.FromString(resp_before.content)
    assert "overview" in pack_before.messages
    assert "live_plugin:greeting" not in pack_before.messages

    register_localizations(
        "live_plugin",
        en_us=LocalizationPack(messages={"greeting": "Hi from plugin"}),
    )

    resp_after = await client.get(f"/localization-pack/{DEFAULT_LOCALE}")
    assert resp_after.status_code == HTTPStatusCodes.OK
    pack_after = http_pb2.LocalizationData.FromString(resp_after.content)
    assert pack_after.messages["live_plugin:greeting"] == "Hi from plugin"
    assert pack_after.messages["overview"] == "overview"

    # Cached hit returns identical payload; missing locale returns 204.
    resp_cached = await client.get(f"/localization-pack/{DEFAULT_LOCALE}")
    assert resp_cached.status_code == HTTPStatusCodes.OK
    assert resp_cached.content == resp_after.content

    missing_resp = await client.get("/localization-pack/nonexistent-locale")
    assert missing_resp.status_code == HTTPStatusCodes.NO_CONTENT

    # Verify async cache hit & unknown locale in registry directly.
    assert await ctx.localization_registry.get_pack_async(DEFAULT_LOCALE) is not None
    assert await ctx.localization_registry.get_pack_async("nonexistent-locale") is None
    assert ctx.localization_registry.get_pack_sync("nonexistent-locale") is None


def test_registry_handles_missing_core_default_pack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing core `en-us` pack falls back safely in lookup helpers."""
    registry = LocalizationRegistry()
    monkeypatch.setattr(
        "pulsarity_localization.load_language_pack_sync",
        lambda _locale: None,
    )

    assert registry.resolve_default_message("any_key", fallback="fb") == "fb"
    assert registry.has_default_message("any_key") is False


class _MissingKeyRuleset:
    """Minimal ruleset with unregistered localization keys."""

    __meta__: ClassVar[RulesetMeta] = RulesetMeta(
        uid="missing_keys_ruleset",
        display_name_key=LocalizationKey("rs_name", "missing_ns"),
        description_key=LocalizationKey("rs_desc", "missing_ns"),
    )

    def __init__(self, race_format: SafeRaceFormat[RulesetCustomFields]) -> None:
        self.race_format = race_format

    def add_lap_record(self, slot: int, record: FullLapData) -> int | None:
        _ = (slot, record)
        return None

    def remove_lap_record(self, slot: int, key: int) -> None:
        _ = (slot, key)

    def is_slot_done(self, slot_num: int) -> bool:
        _ = slot_num
        return False

    def all_slots_finished(self) -> bool:
        return True

    def get_race_results(self) -> Sequence[SlotResult[Any]]:
        return ()

    def get_slot_result(self, slot_num: int) -> SlotResult[Any] | None:
        _ = slot_num
        return None

    def get_laps_iterable(self) -> Iterable[FullLapData]:
        return ()


class _MissingKeyTimer:
    """Minimal timer with unregistered localization keys."""

    __meta__: ClassVar[TimerMeta] = TimerMeta(
        uid="missing_keys_timer",
        display_name_key=LocalizationKey("tm_name", "missing_ns"),
        description_key=LocalizationKey("tm_desc", "missing_ns"),
    )

    def __init__(self, config: EmptyConfig, emitter: TimerEmitter) -> None:
        self.config = config
        self.emitter = emitter

    @property
    def connection_status(self) -> ConnectionStatus:
        return ConnectionStatus.DISCONNECTED

    @property
    def timer_settings(self) -> EmptyTimerSettings:
        return EmptyTimerSettings()

    @property
    def nodes(self) -> Sequence[EmptyNodeSettings]:
        return ()

    async def start(self) -> None:
        return None

    async def shutdown(self) -> None:
        return None

    async def apply_timer_settings(
        self, settings: EmptyTimerSettings, changed: frozenset[str]
    ) -> None:
        _ = (settings, changed)

    async def apply_node_settings(
        self, node_index: int, settings: EmptyNodeSettings, changed: frozenset[str]
    ) -> None:
        _ = (node_index, settings, changed)


def test_warn_missing_localization_keys_logs_missing_and_silent_when_present(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Startup warning logs missing keys and stays silent when keys exist."""
    register_ruleset(_MissingKeyRuleset)
    register_timer(_MissingKeyTimer)

    with caplog.at_level(logging.WARNING):
        _warn_missing_localization_keys()

    assert "missing_ns:rs_name" in caplog.text
    assert "missing_ns:rs_desc" in caplog.text
    assert "missing_ns:tm_name" in caplog.text
    assert "missing_ns:tm_desc" in caplog.text

    caplog.clear()
    register_localizations(
        "missing_ns",
        en_us=LocalizationPack(
            messages={
                "rs_name": "RS",
                "rs_desc": "RS Desc",
                "tm_name": "TM",
                "tm_desc": "TM Desc",
            }
        ),
    )

    with caplog.at_level(logging.WARNING):
        _warn_missing_localization_keys()

    assert caplog.text == ""


def test_native_rulesets_and_timers_have_en_us_keys() -> None:
    """All built-in rulesets and timers reference keys present in `en-us.json`."""
    default_pack = load_language_pack_sync(DEFAULT_LOCALE)
    assert default_pack is not None
    messages = default_pack["messages"]

    native_metas: tuple[RulesetMeta | TimerMeta, ...] = (
        MostLapsRuleset.__meta__,
        MostProgressRuleset.__meta__,
        FastestLapRuleset.__meta__,
        FastestConsecRuleset.__meta__,
        FirstToLapRuleset.__meta__,
        SinusoidalMockTimer.__meta__,
    )

    for meta in native_metas:
        assert meta.display_name_key.qualified in messages
        assert meta.description_key is not None
        assert meta.description_key.qualified in messages
