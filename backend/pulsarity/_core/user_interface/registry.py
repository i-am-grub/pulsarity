"""Central registry for UI elements, pages, page-to-tree mappings, and serialization."""

from __future__ import annotations

import logging
from collections import defaultdict
from itertools import count
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, final

from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import UIElementType
from pulsarity._core.events.server import UIElementUpdate, UIETreeMappingUpdate
from pulsarity._core.user_interface._codec import encode_localized_text
from pulsarity._core.user_interface.elements import UIElementTree
from pulsarity._core.user_interface.pages import UIPage

if TYPE_CHECKING:
    from collections.abc import (
        Awaitable,
        Callable,
        Iterable,
        Iterator,
        Mapping,
        Sequence,
    )
    from collections.abc import Set as AbstractSet

    from google.protobuf.message import Message

    from pulsarity._core.user_interface.elements import (
        UIButtonField,
        UIElement,
        UIMarkdownField,
    )
    from pulsarity._core.user_interface.value_field import UIValueField

logger = logging.getLogger(__name__)

_DEFAULT_PAGE_NAMES = frozenset(
    {
        "admin",
        "admin_overview",
        "event_setup",
        "race",
        "marshal",
        "results",
        "timers",
        "plugins",
        "add_plugin",
    }
)


@final
class UIRegistry:
    """Central registry for live UI elements, pages, mappings, and wire snapshots."""

    __slots__ = (
        "_button_fields",
        "_counter",
        "_mappings",
        "_markdown_fields",
        "_page_names",
        "_pages",
        "_pending_hydrations",
        "_startup_hydrated",
        "_stores",
        "_trees",
        "_value_fields",
    )

    def __init__(self) -> None:
        """Initialize empty element/page stores, counters, and default page names."""
        self._counter: Iterator[int] = count()
        self._trees: dict[int, UIElementTree] = {}
        self._markdown_fields: dict[int, UIMarkdownField] = {}
        self._button_fields: dict[int, UIButtonField] = {}
        self._value_fields: dict[int, UIValueField[Any]] = {}
        self._stores: dict[UIElementType, dict[int, Any]] = {
            UIElementType.ELEMENT_TYPE_ETREE: self._trees,
            UIElementType.ELEMENT_TYPE_MARKDOWN: self._markdown_fields,
            UIElementType.ELEMENT_TYPE_BUTTON: self._button_fields,
            UIElementType.ELEMENT_TYPE_VALUE: self._value_fields,
        }
        self._mappings: dict[str, list[UIElementTree]] = defaultdict(list)
        self._pages: list[UIPage] = []
        self._page_names: set[str] = set(_DEFAULT_PAGE_NAMES)
        self._startup_hydrated: bool = False
        self._pending_hydrations: list[Callable[[], Awaitable[None]]] = []

    def next_uid(self) -> int:
        """Allocate the next monotonically increasing UI UID."""
        return next(self._counter)

    @property
    def trees(self) -> Mapping[int, UIElementTree]:
        """Read-only view of registered `UIElementTree` instances keyed by UID."""
        return MappingProxyType(self._trees)

    @property
    def markdown_fields(self) -> Mapping[int, UIMarkdownField]:
        """Read-only view of registered `UIMarkdownField` instances keyed by UID."""
        return MappingProxyType(self._markdown_fields)

    @property
    def button_fields(self) -> Mapping[int, UIButtonField]:
        """Read-only view of registered `UIButtonField` instances keyed by UID."""
        return MappingProxyType(self._button_fields)

    @property
    def value_fields(self) -> Mapping[int, UIValueField[Any]]:
        """Read-only view of registered `UIValueField` instances keyed by UID."""
        return MappingProxyType(self._value_fields)

    @property
    def pages(self) -> tuple[UIPage, ...]:
        """Snapshot of currently registered `UIPage` instances."""
        return tuple(self._pages)

    @property
    def page_mappings(self) -> Mapping[str, tuple[UIElementTree, ...]]:
        """Read-only snapshot of root `UIElementTree`s mapped to each page name."""
        return MappingProxyType(
            {page_name: tuple(trees) for page_name, trees in self._mappings.items()}
        )

    def _store_for(self, element: UIElement[Any]) -> dict[int, Any]:
        """Return the typed element store corresponding to `element.element_type_id`."""
        store = self._stores.get(element.element_type_id)

        if store is None:
            msg = f"Unsupported UIElement type: {type(element).__name__}"
            raise TypeError(msg)

        return store

    def is_element_registered(self, element: UIElement[Any]) -> bool:
        """Return whether `element` is currently registered."""
        store = self._store_for(element)
        return store.get(element.uid) is element

    def get_element(self, uid: int) -> UIElement[Any] | None:
        """Look up any registered `UIElement` by `uid`."""
        for store in self._stores.values():
            element = store.get(uid)

            if element is not None:
                return element

        return None

    def get_tree(self, uid: int) -> UIElementTree | None:
        """Look up a registered `UIElementTree` by `uid`."""
        return self._trees.get(uid)

    def get_markdown_field(self, uid: int) -> UIMarkdownField | None:
        """Look up a registered `UIMarkdownField` by `uid`."""
        return self._markdown_fields.get(uid)

    def get_button_field(self, uid: int) -> UIButtonField | None:
        """Look up a registered `UIButtonField` by `uid`."""
        return self._button_fields.get(uid)

    def get_value_field(self, uid: int) -> UIValueField[Any] | None:
        """Look up a registered `UIValueField` by `uid`."""
        return self._value_fields.get(uid)

    def register_element(
        self, element: UIElement[Any], *, publish: bool = True
    ) -> None:
        """Register `element` for UI rendering and optionally publish an update.

        Args:
            element: UI element instance to register.
            publish: When `True` (default), publish a `UIElementUpdate` event.

        Raises:
            RuntimeError: If `element` is already registered.
        """
        store = self._store_for(element)

        if element.uid in store:
            msg = f"Element {element} is already registered for use."
            raise RuntimeError(msg)

        store[element.uid] = element

        if publish:
            self.publish_element_update(element)

    def unregister_element(
        self,
        element: UIElement[Any],
        *,
        recursive: bool = False,
        force: bool = False,
    ) -> None:
        """Unregister `element`, detaching it from parent trees and page mappings.

        Args:
            element: Registered `UIElement` or `UIElementTree` to unregister.
            recursive: When `True` and `element` is a `UIElementTree`, also
                unregister registered child elements recursively. Unless
                `force=True`, children still referenced by another registered
                `UIElementTree` or mapped to a page are preserved.
            force: When `True` alongside `recursive=True`, unconditionally
                unregister all descendants even if still referenced elsewhere.

        Raises:
            RuntimeError: If `element` is not currently registered.
        """
        store = self._store_for(element)

        if element.uid not in store:
            msg = f"Element {element} is not registered for use."
            raise RuntimeError(msg)

        children = (
            element._pop_all_elements()
            if recursive and isinstance(element, UIElementTree)
            else ()
        )

        store.pop(element.uid)

        if isinstance(element, UIElementTree):
            self._detach_from_mappings(element)

        self._detach_element(element)
        ctx.event_broker.publish(UIElementUpdate(ui_element=element, removed=True))

        for child in children:
            if not self.is_element_registered(child):
                continue

            if not force and self._is_referenced_externally(child):
                continue

            self.unregister_element(child, recursive=recursive, force=force)

    def publish_element_update(self, element: UIElement[Any]) -> None:
        """Publish a `UIElementUpdate` event if `element` is registered."""
        if not self.is_element_registered(element):
            return

        ctx.event_broker.publish(UIElementUpdate(ui_element=element))

    def _has_registered_parent(self, element: UIElement[Any]) -> bool:
        """Return whether any registered `UIElementTree` contains `element`."""
        return any(element in tree for tree in self._trees.values())

    def _is_mapped_to_any_page(self, tree: UIElementTree) -> bool:
        """Return whether `tree` is mapped to any page."""
        return any(tree in trees for trees in self._mappings.values())

    def _is_referenced_externally(self, element: UIElement[Any]) -> bool:
        """Return whether `element` is still referenced by a tree or page mapping."""
        if self._has_registered_parent(element):
            return True

        return isinstance(element, UIElementTree) and self._is_mapped_to_any_page(
            element
        )

    def _detach_element(self, element: UIElement[Any]) -> None:
        """Remove all occurrences of `element` from registered trees."""
        for tree in tuple(self._trees.values()):
            if tree._detach_child(element):
                self.publish_element_update(tree)

    def _detach_from_mappings(self, tree: UIElementTree) -> None:
        """Remove `tree` from all page mappings and prune empty page lists."""
        affected_pages: list[str] = []
        empty_keys: list[str] = []

        for page_name, trees in self._mappings.items():
            if tree in trees:
                trees[:] = [t for t in trees if t is not tree]
                affected_pages.append(page_name)

                if not trees:
                    empty_keys.append(page_name)

        for key in empty_keys:
            del self._mappings[key]

        for page_name in affected_pages:
            self._publish_mapping_update(page_name)

    def _publish_mapping_update(self, page_name: str) -> None:
        """Publish a `UIETreeMappingUpdate` event for `page_name`."""
        trees = tuple(self._mappings.get(page_name, ()))
        ctx.event_broker.publish(UIETreeMappingUpdate(page_name=page_name, trees=trees))

    def is_page_registered(self, page: UIPage) -> bool:
        """Return whether `page` is currently registered."""
        return page in self._pages

    def is_page_name_registered(self, page: UIPage | str) -> bool:
        """Return whether a page name is registered (case-insensitive)."""
        name = page.name if isinstance(page, UIPage) else page
        return name.lower() in self._page_names

    def register_page(self, page: UIPage) -> None:
        """Register `page` to be exposed in the user interface.

        Raises:
            RuntimeError: If `page` is already registered.
            ValueError: If another page with the same case-insensitive name
                is already registered.
        """
        if page in self._pages:
            msg = f"Page {page.name} is already registered for use."
            raise RuntimeError(msg)

        lower = page.name.lower()

        if lower in self._page_names:
            msg = f"A UI page has already been registered with the name: {lower}"
            raise ValueError(msg)

        self._page_names.add(lower)
        self._pages.append(page)

    def unregister_page(self, page: UIPage) -> None:
        """Unregister `page` from the user interface.

        Raises:
            RuntimeError: If `page` is not currently registered.
        """
        if page not in self._pages:
            msg = f"Page {page.name} is not registered for use."
            raise RuntimeError(msg)

        self._page_names.remove(page.name.lower())
        self._pages.remove(page)

    def map_to_page(
        self,
        tree: UIElementTree,
        page: UIPage | str,
        *,
        publish: bool = True,
    ) -> None:
        """Map `tree` to a page route name and optionally publish a mapping update.

        Raises:
            ValueError: If `tree` is already mapped to `page`.
        """
        if not self.is_element_registered(tree):
            logger.warning(
                "Mapping an unregistered UIElementTree (%s) to a UIPage", tree
            )

        if not self.is_page_name_registered(page):
            logger.warning(
                "Mapping a UIElementTree to an unregistered UIPage (%s)", page
            )

        page_name = page.name if isinstance(page, UIPage) else page

        if tree in self._mappings[page_name]:
            msg = "Element tree already mapped to page"
            raise ValueError(msg)

        self._mappings[page_name].append(tree)

        if publish:
            self._publish_mapping_update(page_name)

    def unmap_from_page(
        self,
        tree: UIElementTree,
        page: UIPage | str,
        *,
        publish: bool = True,
    ) -> None:
        """Remove `tree`'s mapping from a page route name.

        Raises:
            ValueError: If `tree` is not mapped to `page`.
        """
        page_name = page.name if isinstance(page, UIPage) else page
        trees = self._mappings.get(page_name)

        if trees is None or tree not in trees:
            msg = f"Element tree is not mapped to page '{page_name}'"
            raise ValueError(msg)

        trees.remove(tree)

        if not trees:
            del self._mappings[page_name]

        if publish:
            self._publish_mapping_update(page_name)

    def set_page_mapping_order(
        self,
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
        existing = self._mappings.get(page_name)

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
                self._publish_mapping_update(page_name)

    def _authorized_messages[T: Message](
        self,
        elements: Iterable[UIElement[T]],
        scopes: AbstractSet[str],
    ) -> Iterable[T]:
        """Yield permission-filtered protobuf messages for `elements`."""
        return (
            elem.element_to_message() for elem in elements if elem.is_authorized(scopes)
        )

    def pages_to_message(self) -> ui_pb2.UIPages:
        """Convert permission-filtered registered pages to a `UIPages` protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        pages = (
            ui_pb2.UIPage(
                element_id=page.uid,
                parent_name=page.parent_name,
                name=page.name,
                title=(
                    encode_localized_text(page.title_key)
                    if page.title_key is not None
                    else None
                ),
            )
            for page in self._pages
            if page.permission is None or page.permission in scopes
        )
        return ui_pb2.UIPages(pages=pages)

    def mappings_to_message(self) -> ui_pb2.UIETreeMapping:
        """Convert permission-filtered page-to-tree mappings to protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        mapping: dict[str, ui_pb2.MappedElementTrees] = {}

        for page_name, trees in self._mappings.items():
            allowed = [tree for tree in trees if tree.is_authorized(scopes)]

            if allowed:
                mapping[page_name] = ui_pb2.MappedElementTrees(
                    element_ids=(tree.uid for tree in allowed)
                )

        return ui_pb2.UIETreeMapping(mapping=mapping)

    def etrees_to_message(self) -> ui_pb2.UIElementTrees:
        """Convert permission-filtered registered element trees to protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        return ui_pb2.UIElementTrees(
            etrees=self._authorized_messages(self._trees.values(), scopes)
        )

    def markdown_fields_to_message(self) -> ui_pb2.UIMarkdownFields:
        """Convert permission-filtered registered markdown fields to protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        return ui_pb2.UIMarkdownFields(
            fields=self._authorized_messages(self._markdown_fields.values(), scopes)
        )

    def button_fields_to_message(self) -> ui_pb2.UIButtonFields:
        """Convert permission-filtered registered button fields to protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        return ui_pb2.UIButtonFields(
            fields=self._authorized_messages(self._button_fields.values(), scopes)
        )

    def value_fields_to_message(self) -> ui_pb2.UIValueFields:
        """Convert permission-filtered registered value fields to protobuf."""
        scopes = ctx.user_permissions_ctx.get()
        return ui_pb2.UIValueFields(
            fields=self._authorized_messages(self._value_fields.values(), scopes)
        )

    def all_elements_to_message(self) -> ui_pb2.UIData:
        """Aggregate all permission-filtered UI elements and mappings into `UIData`."""
        return ui_pb2.UIData(
            mappings=self.mappings_to_message(),
            etrees=self.etrees_to_message(),
            markdown=self.markdown_fields_to_message(),
            buttons=self.button_fields_to_message(),
            values=self.value_fields_to_message(),
        )

    @property
    def is_startup_hydrated(self) -> bool:
        """Whether initial startup hydration has completed."""
        return self._startup_hydrated

    def queue_hydration(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Queue an async hydration callback to run during server startup."""
        if callback not in self._pending_hydrations:
            self._pending_hydrations.append(callback)

    def unqueue_hydration(self, callback: Callable[[], Awaitable[None]]) -> None:
        """Remove a queued hydration callback if not yet executed."""
        if callback in self._pending_hydrations:
            self._pending_hydrations.remove(callback)

    async def hydrate_pending_bindings(self) -> None:
        """Execute all queued startup hydrations and mark startup as hydrated."""
        pending = list(self._pending_hydrations)
        self._pending_hydrations.clear()

        for callback in pending:
            await callback()

        self._startup_hydrated = True

    def clear(self) -> None:
        """Clear all registered elements, page mappings, and dynamic pages."""
        self._trees.clear()
        self._markdown_fields.clear()
        self._button_fields.clear()
        self._value_fields.clear()
        self._mappings.clear()
        self._pages.clear()
        self._page_names = set(_DEFAULT_PAGE_NAMES)
        self._startup_hydrated = False
        self._pending_hydrations.clear()
