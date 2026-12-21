from collections.abc import Iterable, Sequence
from itertools import count

import pytest

from pulsarity._core.database.raceformat import RaceFormat
from pulsarity._core.timing_interface.timer_manager import FullLapData
from pulsarity._core.race.ruleset import (
    RaceRuleset,
    RaceRulesetManager,
    RulesetMeta,
    SlotResult,
)
from pulsarity.api.ruleset import SoloLapsManager, RulesetCustomFields


class _TestManager(SoloLapsManager):
    def build_score(self): ...


class Badruleset(RaceRuleset):
    """
    ruleset to test bad implementation
    """


class _Testruleset(RaceRuleset):
    """
    ruleset to test good implementation
    """

    __meta__ = RulesetMeta(uid="foo", fields=RulesetCustomFields)

    def __init__(self, race_format: RaceFormat) -> None: ...

    def add_lap_record(self, slot: int, record: FullLapData) -> int: ...

    def remove_lap_record(self, slot: int, key: int) -> None: ...

    def is_slot_done(self, slot_num: int) -> bool: ...

    def all_slots_finished(self): ...

    def get_race_results(self) -> Sequence[SlotResult]: ...

    def get_slot_result(self, slot_num: int) -> SlotResult: ...

    def get_laps_iterable(self) -> Iterable[FullLapData]: ...


def test_register_ruleset_error():
    """
    Test for registration of a bad interface
    """

    with pytest.raises(
        TypeError, match="Attempted to register an abstract race ruleset"
    ):
        RaceRulesetManager.register(Badruleset)


def test_register_ruleset_duplicate_error():
    """
    Test for registration of a bad ruleset
    """

    RaceRulesetManager.register(_Testruleset)
    with pytest.raises(
        RuntimeError, match="Interface type with matching identifier already registered"
    ):
        RaceRulesetManager.register(_Testruleset)


def test_get_ruleset():
    """
    Test getting a registered ruleset
    """
    with pytest.raises(KeyError):
        ruleset = RaceRulesetManager.get_ruleset("foo")

    RaceRulesetManager.register(_Testruleset)
    ruleset = RaceRulesetManager.get_ruleset("foo")
    assert ruleset is _Testruleset
