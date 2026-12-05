"""Custom collections."""

import bisect
from collections.abc import (
    Hashable,
    ItemsView,
    Iterable,
    KeysView,
    Sequence,
    ValuesView,
)
from typing import TYPE_CHECKING, Any, final, overload, override

if TYPE_CHECKING:
    from _typeshed import SupportsRichComparison


class SortedKeysView[U: Hashable](KeysView[U], Sequence[U]):
    """Sorted keys view of `ValueSortedDict`."""

    def __init__(self, mapping: ValueSortedDict[Hashable, SupportsRichComparison]):
        super().__init__(mapping)
        self._mapping = mapping

    @overload
    def __getitem__(self, i: int) -> U: ...
    @overload
    def __getitem__(self, i: slice) -> list[U]: ...
    @override
    def __getitem__(self, i):
        return self._mapping.list[i]


class SortedValuesView[V: "SupportsRichComparison"](ValuesView[V], Sequence[V]):
    """Sorted values view of `ValueSortedDict`."""

    def __init__(self, mapping: ValueSortedDict[Hashable, SupportsRichComparison]):
        super().__init__(mapping)  # ty: ignore[invalid-argument-type]
        self._mapping = mapping

    @overload
    def __getitem__(self, i: int) -> V: ...
    @overload
    def __getitem__(self, i: slice) -> list[V]: ...
    @override
    def __getitem__(self, i):
        if isinstance(i, slice):
            keys = self._mapping.list[i]
            return [self._mapping[key] for key in keys]

        key = self._mapping.list[i]
        return self._mapping[key]


class SortedItemsView[U: Hashable, V: "SupportsRichComparison"](ItemsView[U, V]):
    """Sorted values view of `ValueSortedDict`."""

    def __init__(self, mapping: ValueSortedDict[Hashable, SupportsRichComparison]):
        super().__init__(mapping)  # ty: ignore[invalid-argument-type]
        self._mapping = mapping

    @overload
    def __getitem__(self, i: int) -> tuple[U, V]: ...
    @overload
    def __getitem__(self, i: slice) -> list[tuple[U, V]]: ...
    def __getitem__(self, i):
        if isinstance(i, slice):
            keys = self._mapping.list[i]
            return [(key, self._mapping[key]) for key in keys]

        key = self._mapping.list[i]
        return key, self._mapping[key]


@final
class ValueSortedDict[U: Hashable, V: "SupportsRichComparison"](dict[U, V]):
    """Dictionary with sorted values."""

    __slots__ = ("list",)
    __marker = object()

    def __init__(self, iterable: Iterable[tuple[U, V]] | dict[U, V] = ()):
        super().__init__(iterable)
        self.list: list[U] = sorted(super().keys(), key=self._by_value_key)

    def _by_value_key(self, key: U) -> V:
        return self[key]

    @override
    def __setitem__(self, key: U, item: V):
        if key in self:
            self.list.remove(key)

        super().__setitem__(key, item)

        if not self.list or item >= self[self.list[-1]]:  # ty: ignore[unsupported-operator]
            self.list.append(key)
        else:
            bisect.insort_right(self.list, key, key=self._by_value_key)

    @override
    def __delitem__(self, key: U):
        super().__delitem__(key)
        self.list.remove(key)

    @override
    def clear(self):
        super().clear()
        self.list.clear()

    @override
    def keys(self) -> SortedKeysView[U]:  # ty: ignore[incompatible-method-override]
        return SortedKeysView(self)  # ty: ignore[invalid-argument-type, unsound-return]

    @override
    def values(self) -> SortedValuesView[V]:  # ty: ignore[incompatible-method-override]
        return SortedValuesView(self)  # ty: ignore[invalid-argument-type]

    @override
    def items(self) -> SortedItemsView[U, V]:  # ty: ignore[incompatible-method-override]
        return SortedItemsView(self)  # ty: ignore[invalid-argument-type]

    @overload
    def pop(self, key: U) -> V: ...
    @overload
    def pop[T: Any](self, key: U, default: T) -> V | T: ...
    @override
    def pop(self, key, default=__marker):  # ty: ignore[incompatible-method-override]
        marker = self.__marker
        result = super().pop(key, marker)
        if result is not marker:
            self.list.remove(key)
            return result
        if default is marker:
            raise KeyError(key)
        return default

    @override
    def popitem(self):
        key = self.list.pop()
        return key, super().pop(key)

    @override
    def update(self, mapping):
        super().update(mapping)
        self.list = sorted(super().keys(), key=self._by_value_key)

    @override
    def copy(self):
        return self.__class__(self)

    @override
    def __iter__(self):
        return self.list.__iter__()

    @override
    def __reversed__(self):
        return self.list.__reversed__()

    @override
    def __repr__(self):
        vals = (f"{key}: {self[key]}" for key in self.list)
        return f"{{{', '.join(vals)}}}"

    @override
    def __or__(self, other):
        new = super().__or__(other)
        return self.__class__(new)

    @override
    def __ror__(self, other):
        new = super().__ror__(other)
        return self.__class__(new)

    @override
    def __ior__(self, other):
        super().__ior__(other)
        self.list = sorted(super().keys(), key=self._by_value_key)
        return self
