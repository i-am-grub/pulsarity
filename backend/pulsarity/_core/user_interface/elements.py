"""User interface structural elements and hooks."""

import inspect
import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import InitVar, dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, final, override

from google.protobuf.message import Message

from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.ui_pb2 import UIElementType
from pulsarity._core.fields import (
    LocalizedTextValue,
    validate_bool_value,
    validate_localized_text,
)
from pulsarity._core.user_interface._codec import encode_localized_text

if TYPE_CHECKING:
    from collections.abc import Set as AbstractSet

    from pulsarity._core.database.permission import SystemPerms
    from pulsarity._core.user_interface.pages import UIPage

logger = logging.getLogger(__name__)


class _UnsetPermType:
    """Sentinel type distinguishing omitted `write_permission` from `None`."""

    __slots__ = ()


_UNSET_PERM = _UnsetPermType()

type SyncOrAsyncCallback[**P, R = None] = Callable[P, R | Awaitable[R]]


async def _invoke_callback[**P](
    callback: SyncOrAsyncCallback[P, None],
    *args: P.args,
    **kwargs: P.kwargs,
) -> None:
    """Invoke a sync or async callback directly on the active event loop."""
    result = callback(*args, **kwargs)

    if inspect.isawaitable(result):
        await result


@dataclass(eq=False, slots=True)
class UIElement[T: Message](ABC):
    """Abstract base class for server-managed user interface elements."""

    element_type_id: ClassVar[UIElementType]
    """Wire `UIElementType` discriminator for this element class."""

    uid: int = field(init=False)
    """Unique element identifier assigned by `ctx.ui_registry`."""

    _visible: bool = field(default=True, init=False)
    """Whether this element is currently visible in the user interface."""

    auto_register: InitVar[bool] = field(default=False, kw_only=True)
    """Whether to register the element automatically after initialization."""

    permission: SystemPerms | str | None = field(default=None, kw_only=True)
    """Optional permission scope required to view or interact with this element."""

    def __post_init__(self, auto_register: bool) -> None:
        self.uid = ctx.ui_registry.next_uid()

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
        """Whether the element is registered in `ctx.ui_registry`."""
        return ctx.ui_registry.is_element_registered(self)

    def is_authorized(self, scopes: AbstractSet[str] | None = None) -> bool:
        """Return whether a caller holding `scopes` may view this element.

        When `scopes` is omitted, reads `ctx.user_permissions_ctx`.
        """
        if self.permission is None:
            return True

        active_scopes = ctx.user_permissions_ctx.get() if scopes is None else scopes
        return self.permission in active_scopes

    @property
    def has_per_subscriber_serialization(self) -> bool:
        """Whether protobuf serialization varies per subscriber permissions."""
        return False

    def publish_update_event(self) -> None:
        """Publish a `UIElementUpdate` event when the element is registered."""
        ctx.ui_registry.publish_element_update(self)

    @abstractmethod
    def element_to_message(self) -> T:
        """Convert the element state to its protobuf message."""

    @abstractmethod
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the element state to a `UIElementUpdate` protobuf message."""

    def register(self, *, publish: bool = True) -> None:
        """Register the element in `ctx.ui_registry` for UI rendering."""
        ctx.ui_registry.register_element(self, publish=publish)

    def unregister(self) -> None:
        """Unregister the element and detach it from all registered element trees."""
        ctx.ui_registry.unregister_element(self)


@final
@dataclass(eq=False, slots=True)
class UIElementTree(UIElement[ui_pb2.UIElementTree], Iterable[UIElement[Any]]):
    """Hierarchical container grouping UI elements into sections or fieldsets."""

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_ETREE

    label: LocalizedTextValue | None = None
    """Optional section or fieldset heading label."""

    _elements: list[UIElement[Any]] = field(default_factory=list, init=False)
    """Ordered child elements contained within this tree."""

    def __post_init__(self, auto_register: bool) -> None:
        if self.label is not None:
            validate_localized_text(self.label, name="label")

        super().__post_init__(auto_register)

    @property
    @override
    def has_per_subscriber_serialization(self) -> bool:
        """Tree child lists are filtered per subscriber permissions."""
        return True

    def set_label(
        self, label: LocalizedTextValue | None, *, publish: bool = True
    ) -> None:
        """Update the optional section/fieldset label for this tree."""
        if label is not None:
            validate_localized_text(label, name="label")

        if label != self.label:
            self.label = label

            if publish:
                self.publish_update_event()

    def _add_elements_quiet(self, elements: Iterable[UIElement[Any]]) -> None:
        """Append elements without logging unregistered-state warnings.

        Args:
            elements: Child elements to append directly to `_elements`.
        """
        self._elements.extend(elements)

    def _pop_all_elements(self) -> tuple[UIElement[Any], ...]:
        """Detach and return all child elements without publishing updates.

        Returns:
            Tuple of detached child elements in their prior order.
        """
        children = tuple(self._elements)
        self._elements.clear()

        return children

    def _detach_child(self, element: UIElement[Any]) -> bool:
        """Remove all occurrences of `element` and return whether any existed.

        Args:
            element: Child element reference to detach by identity.

        Returns:
            `True` if at least one matching reference was removed.
        """
        before = len(self._elements)

        if not before:
            return False

        self._elements = [elem for elem in self._elements if elem is not element]

        return len(self._elements) != before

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
        """Convert permission-filtered child elements to protobuf tree entries.

        Returns:
            Generator yielding `UIElementTreeEntry` items visible to the caller.
        """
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
            label=encode_localized_text(self.label) if self.label is not None else None,
        )

    @override
    def to_element_update_message(self) -> ui_pb2.UIElementUpdate:
        """Convert the element tree to a `UIElementUpdate` protobuf message."""
        etree = self.element_to_message()
        return ui_pb2.UIElementUpdate(
            element_type=self.element_type_id, element_id=self.uid, etree=etree
        )

    def map_to_page(self, page: UIPage | str, *, publish: bool = True) -> None:
        """Map this element tree to a page route name."""
        ctx.ui_registry.map_to_page(self, page, publish=publish)

    def unmap_from_page(self, page: UIPage | str, *, publish: bool = True) -> None:
        """Remove this element tree's mapping from a page route name."""
        ctx.ui_registry.unmap_from_page(self, page, publish=publish)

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
        ctx.ui_registry.unregister_element(self, recursive=recursive, force=force)


@final
@dataclass(eq=False, slots=True)
class UIMarkdownField(UIElement[ui_pb2.UIMarkdownField]):
    """User interface sanitized Markdown display field."""

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_MARKDOWN

    text: LocalizedTextValue
    """Sanitized Markdown content rendered by the client."""

    def __post_init__(self, auto_register: bool) -> None:
        validate_localized_text(self.text, name="text")
        super().__post_init__(auto_register)

    def set_text(self, text: LocalizedTextValue, *, publish: bool = True) -> None:
        """Update the Markdown text content."""
        validated = validate_localized_text(text, name="text")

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
            element_id=self.uid,
            visible=self.visible,
            text=encode_localized_text(self.text),
        )


@final
@dataclass(eq=False, slots=True)
class UIButtonField(UIElement[ui_pb2.UIButtonField]):
    """User interface interactive button field with sync or async callback."""

    element_type_id: ClassVar[UIElementType] = UIElementType.ELEMENT_TYPE_BUTTON

    text: LocalizedTextValue
    """Button label text."""
    callback: SyncOrAsyncCallback[[]]
    """Sync or async handler invoked when the button is triggered."""
    description: LocalizedTextValue | None = field(default=None, kw_only=True)
    """Optional help text describing the button action."""
    disabled: bool = field(default=False, kw_only=True)
    """Whether client interaction with this button is disabled."""
    write_permission: SystemPerms | str | _UnsetPermType | None = field(
        default=_UNSET_PERM, kw_only=True
    )
    """Optional permission scope required to trigger this button."""

    def __post_init__(self, auto_register: bool) -> None:
        validate_localized_text(self.text, name="text")

        if self.description is not None:
            validate_localized_text(self.description, name="description")

        validate_bool_value(self.disabled, name="disabled")
        super().__post_init__(auto_register)

    @property
    def effective_write_permission(self) -> SystemPerms | str | None:
        """Permission required to trigger this button."""
        if isinstance(self.write_permission, _UnsetPermType):
            return self.permission

        return self.write_permission

    @property
    @override
    def has_per_subscriber_serialization(self) -> bool:
        """Whether disabled state differs from read visibility per subscriber."""
        return self.effective_write_permission != self.permission

    def can_write(self, scopes: AbstractSet[str] | None = None) -> bool:
        """Return whether a caller holding `scopes` may trigger this button."""
        if not self.is_authorized(scopes):
            return False

        write_perm = self.effective_write_permission

        if write_perm is None:
            return True

        active_scopes = ctx.user_permissions_ctx.get() if scopes is None else scopes
        return write_perm in active_scopes

    def set_text(self, text: LocalizedTextValue, *, publish: bool = True) -> None:
        """Update the button label text."""
        validated = validate_localized_text(text, name="text")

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
            text=encode_localized_text(self.text),
            description=(
                encode_localized_text(self.description)
                if self.description is not None
                else None
            ),
            disabled=self.disabled or not self.can_write(),
        )
