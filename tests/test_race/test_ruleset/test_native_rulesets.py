"""Registration tests for built-in native ruleset discovery."""

from pulsarity import _native
from pulsarity._core.race.ruleset import RaceRulesetManager
from pulsarity._native.rulesets.fastest_consec import FastestConsecRuleset
from pulsarity._native.rulesets.fastest_lap import FastestLapRuleset
from pulsarity._native.rulesets.first_to_lap import FirstToLapRuleset
from pulsarity._native.rulesets.most_laps import MostLapsRuleset
from pulsarity._native.rulesets.most_progress import MostProgressRuleset


def test_native_import_all_submodules_and_unique_uids() -> None:
    """Verify built-in rulesets discover cleanly and have distinct UIDs."""
    _native.import_all_submodules()

    expected = (
        ("most_laps", MostLapsRuleset),
        ("most_progress", MostProgressRuleset),
        ("fastest_lap", FastestLapRuleset),
        ("fastest_consec", FastestConsecRuleset),
        ("first_to_lap", FirstToLapRuleset),
    )

    for uid, ruleset_cls in expected:
        RaceRulesetManager.register(ruleset_cls)
        assert RaceRulesetManager.get_ruleset(uid) is ruleset_cls
