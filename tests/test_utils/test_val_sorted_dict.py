"""100%-coverage unit tests for ValueSortedDict and its sorted views."""

import pytest
from pulsarity._core.utils.collections import ValueSortedDict


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(((1, 1), (3, 3), (2, 2)), id="from-tuple-iterable"),
        pytest.param({1: 1, 3: 3, 2: 2}, id="from-dict-mapping"),
    ],
)
def test_construction_sorts_views(
    source: tuple[tuple[int, int], ...] | dict[int, int],
) -> None:
    """Verify ValueSortedDict sorts keys, values, and items by value on init."""
    mapping = ValueSortedDict(source)

    assert len(mapping) == 3
    assert mapping.keys()[:] == [1, 2, 3]
    assert mapping.values()[:] == [1, 2, 3]
    assert mapping.items()[:] == [(1, 1), (2, 2), (3, 3)]


def test_insert_overwrite_and_delete_maintains_sorted_order() -> None:
    """Verify setitem (new and overwrite) and delitem preserve value sort order."""
    mapping: ValueSortedDict[str, int] = ValueSortedDict()
    mapping["c"] = 30
    mapping["a"] = 10
    mapping["b"] = 20

    assert list(mapping) == ["a", "b", "c"]
    assert list(reversed(mapping)) == ["c", "b", "a"]

    # Overwrite existing key to move it to the end, then to the front
    mapping["a"] = 40
    assert mapping.items()[:] == [("b", 20), ("c", 30), ("a", 40)]

    mapping["a"] = 5
    assert mapping.items()[:] == [("a", 5), ("b", 20), ("c", 30)]

    del mapping["b"]
    assert mapping.items()[:] == [("a", 5), ("c", 30)]
    assert len(mapping) == 2


def test_sorted_views_single_index_and_slice() -> None:
    """Verify integer indexing and slicing on keys, values, and items views."""
    mapping = ValueSortedDict({"high": 100, "low": 10, "mid": 50})

    assert mapping.keys()[0] == "low"
    assert mapping.keys()[-1] == "high"
    assert mapping.keys()[1:] == ["mid", "high"]

    assert mapping.values()[0] == 10
    assert mapping.values()[-1] == 100
    assert mapping.values()[:2] == [10, 50]

    assert mapping.items()[0] == ("low", 10)
    assert mapping.items()[-1] == ("high", 100)
    assert mapping.items()[1:] == [("mid", 50), ("high", 100)]


def test_sort_by_value_with_descending_inserts() -> None:
    """Verify descending insertions remain strictly sorted in ascending value order."""
    keys = range(50)
    values = reversed(keys)

    mapping: ValueSortedDict[int, int] = ValueSortedDict()
    for key, val in zip(keys, values, strict=True):
        mapping[key] = val

    assert mapping.values()[:] == list(range(50))
    assert mapping.keys()[:] == list(reversed(range(50)))


def test_pop_present_default_and_missing_raises() -> None:
    """Verify pop removes keys, returns default when absent, and raises KeyError."""
    mapping = ValueSortedDict({1: 10, 3: 30, 2: 20})

    assert mapping.pop(2) == 20
    assert mapping.keys()[:] == [1, 3]

    assert mapping.pop(99, "fallback") == "fallback"

    with pytest.raises(KeyError, match="99"):
        mapping.pop(99)


def test_popitem_removes_highest_value_first() -> None:
    """Verify popitem pops entries in descending value order."""
    mapping = ValueSortedDict({1: 1, 3: 3, 2: 2})

    assert mapping.popitem() == (3, 3)
    assert mapping.popitem() == (2, 2)
    assert mapping.popitem() == (1, 1)
    assert len(mapping) == 0


def test_union_update_and_in_place_or_operators() -> None:
    """Verify |, reversed |, |=, and update preserve sorted order."""
    left = ValueSortedDict({1: 1, 3: 3, 5: 5})
    right = ValueSortedDict({0: 0, 2: 2, 4: 4})

    merged = left | right
    assert isinstance(merged, ValueSortedDict)
    assert merged.keys()[:] == [0, 1, 2, 3, 4, 5]
    assert left.keys()[:] == [1, 3, 5]

    reverse_merged = {6: 6, -1: -1} | left
    assert isinstance(reverse_merged, ValueSortedDict)
    assert reverse_merged.keys()[:] == [-1, 1, 3, 5, 6]

    left.update(right)
    assert left.keys()[:] == [0, 1, 2, 3, 4, 5]

    right |= left
    assert right.keys()[:] == [0, 1, 2, 3, 4, 5]


def test_copy_clear_and_repr() -> None:
    """Verify copy clones independently, repr is value-ordered, and clear empties."""
    original = ValueSortedDict({"b": 2, "a": 1, "c": 3})
    assert repr(original) == "{a: 1, b: 2, c: 3}"

    cloned = original.copy()
    assert cloned == original
    assert cloned is not original
    cloned["d"] = 0
    assert "d" not in original

    original.clear()
    assert len(original) == 0
    assert original.keys()[:] == []
    assert repr(original) == "{}"


def test_duplicate_values_preserve_insertion_order_and_selective_removal() -> None:
    """Verify duplicate values stay insertion-ordered across setitem, pop, and del."""
    mapping: ValueSortedDict[str, int] = ValueSortedDict()
    mapping["first"] = 10
    mapping["second"] = 10
    mapping["third"] = 10
    mapping["low"] = 5

    assert mapping.keys()[:] == ["low", "first", "second", "third"]

    # Overwriting a key to match an existing value places it after earlier equals
    mapping["low"] = 10
    assert mapping.keys()[:] == ["first", "second", "third", "low"]

    # Deleting/popping one duplicate key leaves sibling equal-valued keys intact
    del mapping["second"]
    assert mapping.keys()[:] == ["first", "third", "low"]
    assert mapping.pop("first") == 10
    assert mapping.keys()[:] == ["third", "low"]

    # popitem removes the last-inserted key among tied maximum values
    assert mapping.popitem() == ("low", 10)
    assert mapping.popitem() == ("third", 10)


def test_empty_and_single_element_edge_cases() -> None:
    """Verify empty-dict errors/views and single-element overwrites."""
    empty: ValueSortedDict[str, int] = ValueSortedDict()
    assert empty.keys()[:] == []
    assert empty.values()[:] == []
    assert empty.items()[:] == []
    assert list(empty) == []
    assert list(reversed(empty)) == []
    assert (empty | {}) == ValueSortedDict()

    with pytest.raises(IndexError, match="pop from empty list"):
        empty.popitem()

    with pytest.raises(KeyError, match="missing"):
        del empty["missing"]

    single: ValueSortedDict[str, int] = ValueSortedDict({"only": 10})
    for new_val in (20, 5, 5):
        single["only"] = new_val
        assert len(single) == 1
        assert single.items()[:] == [("only", new_val)]


def test_overlapping_merges_resort_without_duplicate_keys() -> None:
    """Verify update, |, |=, and reverse | re-sort overlapping keys cleanly."""
    base = ValueSortedDict({"a": 1, "b": 2, "c": 3})

    merged = base | {"a": 10, "d": 0}
    assert merged.items()[:] == [("d", 0), ("b", 2), ("c", 3), ("a", 10)]

    reverse_merged = {"a": 100, "z": 50} | base
    assert isinstance(reverse_merged, ValueSortedDict)
    assert reverse_merged.items()[:] == [("a", 1), ("b", 2), ("c", 3), ("z", 50)]

    base.update({"c": 0, "b": 5})
    assert base.items()[:] == [("c", 0), ("a", 1), ("b", 5)]

    base |= {"a": 9}
    assert base.items()[:] == [("c", 0), ("b", 5), ("a", 9)]


def test_view_negative_indices_stepped_and_empty_slices() -> None:
    """Verify negative indices, stepped slices, and out-of-range slices on views."""
    mapping = ValueSortedDict({"d": 40, "a": 10, "c": 30, "b": 20})

    assert mapping.keys()[-2] == "c"
    assert mapping.keys()[::2] == ["a", "c"]
    assert mapping.keys()[::-1] == ["d", "c", "b", "a"]
    assert mapping.keys()[10:20] == []

    assert mapping.values()[-2] == 30
    assert mapping.values()[::2] == [10, 30]
    assert mapping.values()[::-1] == [40, 30, 20, 10]
    assert mapping.values()[10:20] == []

    assert mapping.items()[-2] == ("c", 30)
    assert mapping.items()[::2] == [("a", 10), ("c", 30)]
    assert mapping.items()[::-1] == [("d", 40), ("c", 30), ("b", 20), ("a", 10)]
    assert mapping.items()[10:20] == []
