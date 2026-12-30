"""User interface structural elements, registries, and hooks."""

import inspect
import logging
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Iterator
from dataclasses import InitVar, dataclass, field
from functools import partial
from itertools import count
from typing import TYPE_CHECKING, Any, ClassVar, Self, override

from google.protobuf.message import Message

from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import UIElementType
from pulsarity._core.events.server import UIElementUpdate, UIETreeMappingUpdate
from pulsarity._core.fields import validate_bool_value, validate_str_value
from pulsarity._core.user_interface.pages import UIPage

if TYPE_CHECKING:
    from collections.abc import Sequence
    from collections.abc import Set as AbstractSet

    from pulsarity._core.database.permission import SystemDefaultPerms

logger = logging.getLogger(__name__)

type SyncOrAsyncCallback[**P, R = None] = Callable[P, R | Awaitable[R]]


async def _invoke_callback[**P](
    callback: SyncOrAsyncCallback[P, None],
    *args: P.args,
    **kwargs: P.kwargs,
) -> None:
    result = callback(*args, **kwargs)
    if inspect.isawaitable(result):
        await result


@dataclass(eq=False, slots=True)
class UIElement[T: Message](ABC):
    """Abstract base class for server-managed user interface elements."""

    element_type_id: ClassVar[UIElementType]
    _store: ClassVar[dict[int, UIElement[Any]]]

    _counter: ClassVar[Iterator[int]] = count()
    uid: int = field(default_factory=partial(next, _counter), init=False)

    _visible: bool = field(default=True, init=False)

    auto_register: InitVar[bool] = field(default=False, kw_only=True)
    permission: SystemDefaultPerms | str | None = field(default=None, kw_only=True)

    def __post_init__(self, auto_register: bool) -> None:
        if auto_register:
            self.register()

    @property
    def visible(self) -> bool:
        """Whether the element is currently visible in the user interface."""
        return self._visible

    @visible.setter
    def visible(self, value: bool) -> None:
        validated = validate_bool_value(value, name="visible")
        if validated != self._visible:
            self._visible = validated
            self.publish_update_event()

    def set_visible(self, *, publish: bool = True) -> None:
        """Set the element to be visible.

        Args:
            publish: When `True` (default), publish a `UIElementUpdate` if
                registered and visibility changed.
        """
        if not self._visible:
            self._visible = True

            if publish:
                self.publish_update_event()

    def set_invisible(self, *, publish: bool = True) -> None:
        """Set the element to be invisible.

        Args:
            publish: When `True` (default), publish a `UIElementUpdate` if
                registered and visibility changed.
        """
        if self._visible:
            self._visible = False

            if publish:
                self.publish_update_event()

    @property
    def registered(self) -> bool:
        """Whether the element is registered in its global element store."""
        return self.uid in self._store

    def is_authorized(self, scopes: AbstractSet[str] | None = None) -> bool:
        """Return whether a caller holding `scopes` may access this element.

        When `scopes` is omitted, reads `ctx.user_permissions_ctx`.
        """
        if self.permission is None:
            return True
        active_scopes = ctx.user_permissions_ctx.get() if scopes is None else scopes
        return self.permission in active_scopes

    @classmethod
    def get_element_by_uid(cls, uid: int) -> Self | None:
        """Look up a registered element from the class store by `uid`."""
        element = cls._store.get(uid)
        if isinstance(element, cls):
            return element

        return None

    def publish_update_event(self) -> None:
        """Publish a `UIElementUpdate` event when the element is registered."""
        if not self.registered:
            return

        evt = UIElementUpdate(ui_element=self)
        ctx.event_broker.publish(evt)

    @abstractmethod
    def element_to_message(self) -> T:
        """Convert the element state to its protobuf message."""

    @abstractmethod
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the element state to a `UIElementUpdate` protobuf message."""

    @classmethod
    def store_element_message(cls) -> Iterable[T]:
        """Generate permission-filtered element messages from the store."""
        scopes = ctx.user_permissions_ctx.get()
        return (
            elem.element_to_message()
            for elem in cls._store.values()
            if isinstance(elem, cls) and elem.is_authorized(scopes)
        )

    @classmethod
    @abstractmethod
    def store_to_message(cls) -> Message:
        """Convert all visible elements in this store to a protobuf message."""

    def register(self, *, publish: bool = True) -> None:
        """Register the element in its class store for UI rendering."""
        if self.uid in self._store:
            msg = f"Element {self} is already registered for use."
            raise RuntimeError(msg)

        self._store[self.uid] = self
        if publish:
            self.publish_update_event()

    def unregister(self) -> None:
        """Unregister the element and detach it from all registered element trees."""
        if self.uid not in self._store:
            msg = f"Element {self} is not registered for use."
            raise RuntimeError(msg)

        self._store.pop(self.uid)
        UIElementTree._detach_element(self)
        ctx.event_broker.publish(UIElementUpdate(ui_element=self, removed=True))

    @classmethod
    def _clear_registered(cls) -> None:
        """Clear all registered elements from the class store."""
        cls._store.clear()


@dataclass(eq=False, slots=True)
class UIElementTree(UIElement[ui_pb2.UIElementTree], Iterable[UIElement[Any]]):
    """Hierarchical container grouping UI elements into sections or fieldsets."""

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_ETREE
    _store: ClassVar[dict[int, UIElement[Any]]] = {}

    _mapping_store: ClassVar[dict[str, list[UIElementTree]]] = defaultdict(list)

    label: str | None = None
    _elements: list[UIElement[Any]] = field(default_factory=list, init=False)

    def __post_init__(self, auto_register: bool) -> None:
        if self.label is not None:
            validate_str_value(self.label, name="label")

        super().__post_init__(auto_register)

    def set_label(self, label: str | None, *, publish: bool = True) -> None:
        """Update the optional section/fieldset label for this tree."""
        if label is not None:
            validate_str_value(label, name="label")

        if label != self.label:
            self.label = label

            if publish:
                self.publish_update_event()

    def _add_elements_quiet(self, elements: Iterable[UIElement[Any]]) -> None:
        """Append elements without logging unregistered-state warnings."""
        self._elements.extend(elements)

    def add_element(self, element: UIElement[Any], *, publish: bool = True) -> None:
        """Add an element to the tree and optionally publish a tree update."""
        if not self.registered:
            logger.warning(
                "Adding an element to an unregistered UIElementTree (%s)", self
            )

        if not element.registered:
            logger.warning(
                "Adding an unregistered element (%s) to a UIElementTree", element
            )

        self._elements.append(element)
        if publish:
            self.publish_update_event()

    def remove_element(self, element: UIElement[Any], *, publish: bool = True) -> None:
        """Remove an element from the tree and optionally publish a tree update."""
        self._elements.remove(element)
        if publish:
            self.publish_update_event()

    @override
    def __iter__(self):
        yield from self._elements

    def __contains__(self, key: object) -> bool:
        return key in self._elements

    def _convert_entries(self) -> Iterable[ui_pb2.UIElementTreeEntry]:
        """Convert child element references to protocol buffer entries."""
        scopes = ctx.user_permissions_ctx.get()
        return (
            ui_pb2.UIElementTreeEntry(type=elem.element_type_id, element_id=elem.uid)
            for elem in self._elements
            if elem.is_authorized(scopes)
        )

    @override
    def element_to_message(self) -> ui_pb2.UIElementTree:
        """Convert the element tree state to a protobuf message."""
        return ui_pb2.UIElementTree(
            element_id=self.uid,
            visible=self.visible,
            elements=self._convert_entries(),
            label=self.label,
        )

    @override
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the element tree to a `UIElementUpdate` protobuf message."""
        etree = self.element_to_message()
        return ui_pb2.UIElementUpdate(
            element_type=self.element_type_id, element_id=self.uid, etree=etree
        )

    @override
    @classmethod
    def store_to_message(cls) -> ui_pb2.UIElementTrees:
        """Convert all stored element trees to a protobuf message."""
        return ui_pb2.UIElementTrees(etrees=cls.store_element_message())

    @classmethod
    def _publish_mapping_update(cls, page_name: str) -> None:
        trees = tuple(cls._mapping_store.get(page_name, ()))
        ctx.event_broker.publish(UIETreeMappingUpdate(page_name=page_name, trees=trees))

    def map_to_page(self, page: UIPage | str, *, publish: bool = True) -> None:
        """Map this element tree to a page route name."""
        if not self.registered:
            logger.warning(
                "Mapping an unregistered UIElementTree (%s) to a UIPage", self
            )

        if not UIPage.is_name_registered(page):
            logger.warning(
                "Mapping a UIElementTree to an unregistered UIPage (%s)", page
            )

        page_name = page.name if isinstance(page, UIPage) else page

        if self in self._mapping_store[page_name]:
            msg = "Element tree already mapped to page"
            raise ValueError(msg)

        self._mapping_store[page_name].append(self)
        if publish:
            self._publish_mapping_update(page_name)

    def unmap_from_page(self, page: UIPage | str, *, publish: bool = True) -> None:
        """Remove this element tree's mapping from a page route name."""
        page_name = page.name if isinstance(page, UIPage) else page
        trees = self._mapping_store.get(page_name)

        if trees is None or self not in trees:
            msg = f"Element tree is not mapped to page '{page_name}'"
            raise ValueError(msg)

        trees.remove(self)

        if not trees:
            del self._mapping_store[page_name]

        if publish:
            self._publish_mapping_update(page_name)

    @classmethod
    def set_page_mapping_order(
        cls,
        page: UIPage | str,
        ordered_trees: Sequence[UIElementTree],
        *,
        publish: bool = True,
    ) -> None:
        """Reorder mapped trees for `page` and optionally publish one mapping update.

        Any additional trees mapped to `page` that are not in `ordered_trees`
        preserve their relative order after `ordered_trees`.

        Args:
            page: Target `UIPage` or route name.
            ordered_trees: Unique subset (or full set) of trees already mapped
                to `page`, in their desired leading order.
            publish: When `True` (default), publish a single
                `UIETreeMappingUpdate` if the order changed.

        Raises:
            ValueError: If `ordered_trees` contains duplicates or trees not
                mapped to `page`.
        """
        page_name = page.name if isinstance(page, UIPage) else page
        existing = cls._mapping_store.get(page_name)

        if existing is None:
            if not ordered_trees:
                return

            msg = f"No element trees are mapped to page '{page_name}'"
            raise ValueError(msg)

        existing_set = set(existing)
        seen: set[UIElementTree] = set()
        reordered: list[UIElementTree] = []

        for tree in ordered_trees:
            if tree not in existing_set:
                msg = f"Element tree is not mapped to page '{page_name}'"
                raise ValueError(msg)

            if tree in seen:
                msg = "Duplicate element tree in reorder sequence"
                raise ValueError(msg)

            seen.add(tree)
            reordered.append(tree)

        reordered.extend(tree for tree in existing if tree not in seen)

        if reordered != existing:
            existing[:] = reordered

            if publish:
                cls._publish_mapping_update(page_name)

    @override
    def unregister(self, *, recursive: bool = False, force: bool = False) -> None:
        """Unregister this tree, detaching it from page mappings and parent trees.

        Args:
            recursive: When `True`, also unregister registered child elements
                (recursively for child `UIElementTree` instances). Unless
                `force=True`, children still referenced by another registered
                `UIElementTree` or mapped to a page are preserved.
            force: When `True` alongside `recursive=True`, unconditionally
                unregister all descendants even if they are still referenced by
                other registered trees or page mappings.
        """
        if self.uid not in self._store:
            msg = f"Element {self} is not registered for use."
            raise RuntimeError(msg)

        children = tuple(self._elements) if recursive else ()
        if recursive:
            self._elements.clear()

        self._store.pop(self.uid)
        self._detach_from_mappings(self)
        self._detach_element(self)
        ctx.event_broker.publish(UIElementUpdate(ui_element=self, removed=True))

        for child in children:
            if not child.registered:
                continue
            if not force and self._is_referenced_externally(child):
                continue
            if isinstance(child, UIElementTree):
                child.unregister(recursive=True, force=force)
            else:
                child.unregister()

    @classmethod
    def _has_registered_parent(cls, element: UIElement[Any]) -> bool:
        """Return whether any registered `UIElementTree` contains `element`."""
        return any(
            isinstance(tree, UIElementTree) and element in tree._elements
            for tree in cls._store.values()
        )

    @classmethod
    def _is_mapped_to_any_page(cls, tree: UIElementTree) -> bool:
        """Return whether `tree` is mapped to any page in `_mapping_store`."""
        return any(tree in trees for trees in cls._mapping_store.values())

    @classmethod
    def _is_referenced_externally(cls, element: UIElement[Any]) -> bool:
        """Return whether `element` is still referenced by a tree or page mapping."""
        if cls._has_registered_parent(element):
            return True

        return isinstance(element, UIElementTree) and cls._is_mapped_to_any_page(
            element
        )

    @classmethod
    def _detach_element(cls, element: UIElement[Any]) -> None:
        """Remove all occurrences of `element` from registered trees."""
        for tree in tuple(cls._store.values()):
            if not isinstance(tree, UIElementTree):
                continue
            before = len(tree._elements)
            tree._elements = [elem for elem in tree._elements if elem is not element]
            if len(tree._elements) != before:
                tree.publish_update_event()

    @classmethod
    def _detach_from_mappings(cls, tree: UIElementTree) -> None:
        """Remove `tree` from all page mappings and prune empty page lists."""
        affected_pages: list[str] = []
        empty_keys: list[str] = []
        for page_name, trees in cls._mapping_store.items():
            if tree in trees:
                trees[:] = [t for t in trees if t is not tree]
                affected_pages.append(page_name)

                if not trees:
                    empty_keys.append(page_name)

        for key in empty_keys:
            del cls._mapping_store[key]

        for page_name in affected_pages:
            cls._publish_mapping_update(page_name)

    @classmethod
    def _etree_to_ids(
        cls, etrees: Iterable[UIElementTree]
    ) -> ui_pb2.MappedElementTrees:
        ids = (tree.uid for tree in etrees)
        return ui_pb2.MappedElementTrees(element_ids=ids)

    @classmethod
    def mappings_to_message(cls) -> ui_pb2.UIETreeMapping:
        """Convert permission-filtered page-to-tree mappings to protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        mapping: dict[str, ui_pb2.MappedElementTrees] = {}

        for page_name, trees in cls._mapping_store.items():
            allowed = [tree for tree in trees if tree.is_authorized(scopes)]

            if allowed:
                mapping[page_name] = cls._etree_to_ids(allowed)

        return ui_pb2.UIETreeMapping(mapping=mapping)

    @override
    @classmethod
    def _clear_registered(cls) -> None:
        """Clear all registered element trees and page mappings."""
        super()._clear_registered()
        cls._mapping_store.clear()


@dataclass(eq=False, slots=True)
class UIMarkdownField(UIElement[ui_pb2.UIMarkdownField]):
    """User interface sanitized Markdown display field."""

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_MARKDOWN
    _store: ClassVar[dict[int, UIElement[Any]]] = {}

    text: str

    def __post_init__(self, auto_register: bool) -> None:
        validate_str_value(self.text, name="text")
        super().__post_init__(auto_register)

    def set_text(self, text: str, *, publish: bool = True) -> None:
        """Update the Markdown text content."""
        validated = validate_str_value(text, name="text")
        if validated != self.text:
            self.text = validated

            if publish:
                self.publish_update_event()

    @override
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the markdown field to a `UIElementUpdate` protobuf message."""
        markdown = self.element_to_message()
        return ui_pb2.UIElementUpdate(
            element_type=self.element_type_id, element_id=self.uid, markdown=markdown
        )

    @override
    def element_to_message(self) -> ui_pb2.UIMarkdownField:
        """Convert the markdown field to a protobuf message."""
        return ui_pb2.UIMarkdownField(
            element_id=self.uid, visible=self.visible, text=self.text
        )

    @override
    @classmethod
    def store_to_message(cls) -> ui_pb2.UIMarkdownFields:
        """Convert all stored markdown fields to a protobuf message."""
        return ui_pb2.UIMarkdownFields(fields=cls.store_element_message())


@dataclass(eq=False, slots=True)
class UIButtonField(UIElement[ui_pb2.UIButtonField]):
    """User interface interactive button field with sync or async callback."""

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_BUTTON
    _store: ClassVar[dict[int, UIElement[Any]]] = {}

    text: str
    callback: SyncOrAsyncCallback[[]]
    description: str | None = field(default=None, kw_only=True)
    disabled: bool = field(default=False, kw_only=True)

    def __post_init__(self, auto_register: bool) -> None:
        validate_str_value(self.text, name="text")

        if self.description is not None:
            validate_str_value(self.description, name="description")

        validate_bool_value(self.disabled, name="disabled")
        super().__post_init__(auto_register)

    def set_text(self, text: str, *, publish: bool = True) -> None:
        """Update the button label text."""
        validated = validate_str_value(text, name="text")

        if validated != self.text:
            self.text = validated

            if publish:
                self.publish_update_event()

    def set_disabled(self, disabled: bool, *, publish: bool = True) -> None:
        """Update whether the button is disabled."""
        validated = validate_bool_value(disabled, name="disabled")

        if validated != self.disabled:
            self.disabled = validated

            if publish:
                self.publish_update_event()

    async def trigger(self) -> None:
        """Invoke the button callback (sync or async) unless disabled.

        Raises:
            ValueError: If the button is currently disabled.
        """
        if self.disabled:
            msg = f"Button '{self.text}' is disabled"
            raise ValueError(msg)

        await _invoke_callback(self.callback)

    @override
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the button field to a `UIElementUpdate` protobuf message."""
        button = self.element_to_message()
        return ui_pb2.UIElementUpdate(
            element_type=self.element_type_id, element_id=self.uid, button=button
        )

    @override
    def element_to_message(self) -> ui_pb2.UIButtonField:
        """Convert the button field to a protobuf message."""
        return ui_pb2.UIButtonField(
            element_id=self.uid,
            visible=self.visible,
            text=self.text,
            description=self.description,
            disabled=self.disabled,
        )

    @override
    @classmethod
    def store_to_message(cls) -> ui_pb2.UIButtonFields:
        """Convert all stored button fields to a protobuf message."""
        return ui_pb2.UIButtonFields(fields=cls.store_element_message())
