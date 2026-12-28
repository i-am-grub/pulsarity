"""Registration tests for built-in native ruleset auto-discovery."""

import sys
from typing import TYPE_CHECKING

from pulsarity import _native
from pulsarity._core.race.ruleset import RaceRulesetManager
from pulsarity._core.utils.fields import is_field_schema

if TYPE_CHECKING:
    import pytest


def test_native_import_all_submodules_auto_registers_rulesets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """import_all_submodules discovers and registers all built-in rulesets."""
    for mod_name in list(sys.modules):
        if mod_name.startswith("pulsarity._native.rulesets."):
            monkeypatch.delitem(sys.modules, mod_name)

    _native.import_all_submodules()

    expected = (
        ("most_laps", "MostLapsRuleset"),
        ("most_progress", "MostProgressRuleset"),
        ("fastest_lap", "FastestLapRuleset"),
        ("fastest_consec", "FastestConsecRuleset"),
        ("first_to_lap", "FirstToLapRuleset"),
    )

    for uid, expected_class_name in expected:
        ruleset_cls = RaceRulesetManager.get_ruleset(uid)
        assert ruleset_cls.__name__ == expected_class_name
        assert is_field_schema(ruleset_cls.__meta__.fields) is True
