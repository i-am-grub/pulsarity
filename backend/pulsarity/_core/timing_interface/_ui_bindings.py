"""Internal UI projection coordinator for active timers and their nodes."""

import asyncio
import logging
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Any, final

from pulsarity._core import ctx
from pulsarity._core.fields import has_dynamic_choices, resolve_schema_choices
from pulsarity._core.permission import SystemPerms
from pulsarity._core.timing_interface.timer_interface import ConnectionStatus
from pulsarity._core.user_interface.projection import (
    BoundAction,
    LiveSchemaBinding,
    UIProjectionOptions,
)

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Mapping, Sequence

    from pulsarity._core.fields import FieldChoice
    from pulsarity._core.timing_interface.timer_interface import (
        NodeSettings,
        TimerInterface,
        TimerSettings,
    )
    from pulsarity._core.timing_interface.timer_manager import (
        RegisteredTimerSpec,
        TimerInterfaceManager,
    )
    from pulsarity._core.user_interface.elements import UIElementTree

logger = logging.getLogger(__name__)

TIMERS_PAGE_NAME = "timers"


@dataclass(frozen=True, slots=True, kw_only=True)
class TimerBindingContext:
    """Static metadata and manager reference shared across a timer's UI bindings."""

    manager: TimerInterfaceManager
    """Owning `TimerInterfaceManager` routing UI writebacks and actions."""

    timer_id: uuid.UUID
    """Unique instance UUID of the bound timer."""

    spec: RegisteredTimerSpec
    """Registered timer metadata and action specifications."""

    nodes: Sequence[NodeSettings] | None = None
    """Optional baseline node settings overriding `interface.nodes` for UI."""


@dataclass(slots=True)
class _NodeUIState:
    """Mutable per-node UI binding and coalesced rebuild state for one timer."""

    bindings: list[LiveSchemaBinding[Any]]
    """Ordered depth-1 `LiveSchemaBinding` instances for the timer's nodes."""

    rebuild_task: asyncio.Task[None] | None = None
    """In-flight coalesced task rebuilding node bindings, if active."""

    rebuild_pending: bool = False
    """Set by `sync_nodes()` and cleared by `_rebuild_nodes_loop()`."""


def timer_tree_label(display_name: str, index: int) -> str:
    """Format the depth-0 section label for an active timer at `index`."""
    return f"{display_name} #{index + 1}"


def node_tree_label(node_index: int) -> str:
    """Format the depth-1 fieldset label for a timer node at `node_index`."""
    return f"Node {node_index + 1}"


def is_timer_offline(status: ConnectionStatus) -> bool:
    """Return whether timer UI controls should be disabled for `status`."""
    return status is not ConnectionStatus.CONNECTED


def _build_timer_binding(
    context: TimerBindingContext,
    *,
    index: int,
    timer_settings: TimerSettings,
    disabled: bool,
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
) -> LiveSchemaBinding[Any]:
    """Construct an unregistered depth-0 `LiveSchemaBinding` for a timer.

    Args:
        context: Static timer metadata and owning manager reference.
        index: Zero-based track index used to format the section label.
        timer_settings: Current timer-level `@field_schema` instance.
        disabled: Whether projected controls start disabled.
        resolved_choices: Optional pre-resolved dynamic choices for `timer_settings`.

    Returns:
        An unregistered depth-0 `LiveSchemaBinding`.
    """

    async def _on_timer_field_change(field_name: str, value: object) -> None:
        """Route a depth-0 timer field writeback through the timer manager."""
        await context.manager.update_timer_settings(
            context.timer_id, {field_name: value}
        )

    actions = tuple(
        BoundAction(
            spec=action_spec,
            callback=partial(
                context.manager.run_timer_action, context.timer_id, action_spec.uid
            ),
        )
        for action_spec in context.spec.timer_actions.values()
    )

    return LiveSchemaBinding.create(
        timer_settings,
        on_field_change=_on_timer_field_change,
        actions=actions,
        resolved_choices=resolved_choices,
        options=UIProjectionOptions(
            label=timer_tree_label(
                ctx.localization_registry.resolve_default_message(
                    context.spec.meta.display_name_key,
                    fallback=context.spec.meta.uid,
                ),
                index,
            ),
            disabled=disabled,
            permission=SystemPerms.TIMERS_READ,
            write_permission=SystemPerms.TIMERS_WRITE,
            auto_register=False,
        ),
    )


def _build_node_bindings(
    context: TimerBindingContext,
    *,
    nodes: Sequence[NodeSettings],
    disabled: bool,
    resolved_choices: Mapping[str, Sequence[FieldChoice[Any]]] | None = None,
) -> list[LiveSchemaBinding[Any]]:
    """Construct unregistered depth-1 `LiveSchemaBinding`s for each timer node.

    Args:
        context: Static timer metadata and owning manager reference.
        nodes: Ordered per-node `@field_schema` instances from the timer.
        disabled: Whether projected controls start disabled.
        resolved_choices: Optional pre-resolved dynamic choices for `node_settings`.

    Returns:
        Ordered list of unregistered depth-1 `LiveSchemaBinding`s.
    """

    async def _on_node_field_change(
        node_idx: int, field_name: str, value: object
    ) -> None:
        """Route a depth-1 node field writeback through the timer manager."""
        await context.manager.update_node_settings(
            context.timer_id, node_idx, {field_name: value}
        )

    bindings: list[LiveSchemaBinding[Any]] = []

    for node_idx, node_settings in enumerate(nodes):
        actions = tuple(
            BoundAction(
                spec=action_spec,
                callback=partial(
                    context.manager.run_node_action,
                    context.timer_id,
                    node_idx,
                    action_spec.uid,
                ),
            )
            for action_spec in context.spec.node_actions.values()
        )

        binding = LiveSchemaBinding.create(
            node_settings,
            on_field_change=partial(_on_node_field_change, node_idx),
            actions=actions,
            resolved_choices=resolved_choices,
            options=UIProjectionOptions(
                label=node_tree_label(node_idx),
                disabled=disabled,
                permission=SystemPerms.TIMERS_READ,
                write_permission=SystemPerms.TIMERS_WRITE,
                auto_register=False,
            ),
        )
        bindings.append(binding)

    return bindings


def _replace_node_bindings(
    timer_binding: LiveSchemaBinding[Any],
    old_bindings: Sequence[LiveSchemaBinding[Any]],
    new_bindings: Sequence[LiveSchemaBinding[Any]],
) -> None:
    """Swap node child bindings on `timer_binding.tree` with a single tree update.

    Args:
        timer_binding: Owning depth-0 timer `LiveSchemaBinding`.
        old_bindings: Existing depth-1 node bindings to remove and unregister.
        new_bindings: Newly constructed unregistered depth-1 node bindings.
    """
    for old_binding in old_bindings:
        if old_binding.tree in timer_binding.tree:
            timer_binding.tree.remove_element(old_binding.tree, publish=False)

        old_binding.unregister()

    for new_binding in new_bindings:
        new_binding.register()
        timer_binding.tree.add_element(new_binding.tree, publish=False)

    timer_binding.tree.publish_update_event()


@final
class TimerUIBinding:
    """Owns the live depth-0 timer panel and depth-1 node subtrees for one timer."""

    __slots__ = ("_context", "_detached", "_nodes", "_timer_binding")

    def __init__(
        self,
        *,
        context: TimerBindingContext,
        timer_binding: LiveSchemaBinding[Any],
        node_bindings: list[LiveSchemaBinding[Any]],
    ) -> None:
        self._context = context
        """Static timer metadata and manager reference."""

        self._timer_binding = timer_binding
        """Depth-0 `LiveSchemaBinding` for timer-level settings and actions."""

        self._nodes = _NodeUIState(bindings=node_bindings)
        """Per-node child bindings and coalesced rebuild coordination state."""

        self._detached: bool = False
        """Set by `detach()` to guard late callbacks and abort rebuilds."""

    @classmethod
    async def attach(
        cls,
        context: TimerBindingContext,
        interface: TimerInterface[Any, Any, Any],
        *,
        index: int,
        status_getter: Callable[[], ConnectionStatus],
        publish_mapping: bool,
    ) -> TimerUIBinding:
        """Build, register, and map timer and node `LiveSchemaBinding`s.

        Constructs all bindings unregistered first so any validation or async
        `ChoiceProvider` failure leaves global UI stores untouched.

        Args:
            context: Static timer metadata and owning manager reference.
            interface: Started timer interface supplying initial settings and nodes.
            index: Zero-based track index for the initial section label.
            status_getter: Zero-arg callable returning the timer's current status.
            publish_mapping: Whether to publish `UIETreeMappingUpdate` on map.

        Returns:
            An attached, registered `TimerUIBinding`.
        """
        initial_disabled = is_timer_offline(status_getter())
        effective_nodes = interface.nodes if context.nodes is None else context.nodes

        timer_choices = (
            await resolve_schema_choices(context.spec.meta.timer_settings)
            if has_dynamic_choices(context.spec.meta.timer_settings)
            else None
        )
        node_choices = (
            await resolve_schema_choices(context.spec.meta.node_settings)
            if effective_nodes and has_dynamic_choices(context.spec.meta.node_settings)
            else None
        )

        timer_binding = _build_timer_binding(
            context,
            index=index,
            timer_settings=interface.timer_settings,
            disabled=initial_disabled,
            resolved_choices=timer_choices,
        )
        node_bindings = _build_node_bindings(
            context,
            nodes=effective_nodes,
            disabled=initial_disabled,
            resolved_choices=node_choices,
        )

        # Re-read status in case it changed while awaiting ChoiceProviders.
        current_disabled = is_timer_offline(status_getter())

        if current_disabled != initial_disabled:
            timer_binding.set_disabled(current_disabled, publish=False)

            for node_binding in node_bindings:
                node_binding.set_disabled(current_disabled, publish=False)

        timer_binding.register()

        for node_binding in node_bindings:
            node_binding.register()
            timer_binding.tree.add_element(node_binding.tree, publish=False)

        if node_bindings:
            timer_binding.tree.publish_update_event()

        timer_binding.tree.map_to_page(TIMERS_PAGE_NAME, publish=publish_mapping)

        return cls(
            context=context,
            timer_binding=timer_binding,
            node_bindings=node_bindings,
        )

    @property
    def tree(self) -> UIElementTree:
        """The depth-0 `UIElementTree` representing this timer on the timers page."""
        return self._timer_binding.tree

    def _is_active(self) -> bool:
        """Return whether this binding is still attached and registered."""
        return not self._detached and self._timer_binding.registered

    @property
    def registered(self) -> bool:
        """Whether this binding is still attached and registered."""
        return self._is_active()

    def update_index_label(self, index: int) -> None:
        """Update the depth-0 section label to match the timer's track `index`."""
        meta = self._context.spec.meta
        self._timer_binding.tree.set_label(
            timer_tree_label(
                ctx.localization_registry.resolve_default_message(
                    meta.display_name_key,
                    fallback=meta.uid,
                ),
                index,
            )
        )

    def sync_connection_status(self, status: ConnectionStatus) -> None:
        """Disable or re-enable timer and node controls based on `status`."""
        if self._detached:
            return

        disabled = is_timer_offline(status)
        self._timer_binding.set_disabled(disabled)

        for node_binding in self._nodes.bindings:
            node_binding.set_disabled(disabled)

    def sync_timer_settings(self, settings: TimerSettings) -> None:
        """Push updated timer-level settings into the depth-0 live binding."""
        if self._detached:
            return

        self._timer_binding.sync_from_schema(settings)

    def sync_single_node(self, node_index: int, settings: NodeSettings) -> None:
        """Push updated settings for one node when its binding index is in range."""
        if self._detached or node_index >= len(self._nodes.bindings):
            return

        self._nodes.bindings[node_index].sync_from_schema(settings)

    def sync_nodes(
        self,
        nodes_getter: Callable[[], Sequence[NodeSettings]],
        status_getter: Callable[[], ConnectionStatus],
    ) -> None:
        """Sync per-node bindings in place or schedule a coalesced async rebuild.

        When the node count is unchanged and no rebuild is already in flight,
        existing node bindings are updated synchronously in place. When the node
        count changed and `NodeSettings` has no dynamic `ChoiceProvider`s, node
        bindings are rebuilt synchronously in place without spawning a task.
        Otherwise a single coalesced task resolves providers and rebuilds the
        depth-1 node trees.
        """
        if self._detached:
            return

        nodes = nodes_getter()

        if self._nodes.rebuild_task is None and len(nodes) == len(self._nodes.bindings):
            for node_binding, node_settings in zip(
                self._nodes.bindings, nodes, strict=True
            ):
                node_binding.sync_from_schema(node_settings)

            return

        if not has_dynamic_choices(self._context.spec.meta.node_settings):
            new_bindings = _build_node_bindings(
                self._context,
                nodes=nodes,
                disabled=is_timer_offline(status_getter()),
            )
            _replace_node_bindings(
                self._timer_binding,
                self._nodes.bindings,
                new_bindings,
            )
            self._nodes.bindings = new_bindings

            return

        self._nodes.rebuild_pending = True

        if self._nodes.rebuild_task is not None and not self._nodes.rebuild_task.done():
            return

        task = ctx.evt_loop.create_task(
            self._rebuild_nodes_loop(nodes_getter, status_getter),
            eager_start=True,
        )

        if not task.done():
            self._nodes.rebuild_task = task
            ctx.background_tasks.add_pregenerated_task(task)

    async def wait_for_node_sync(self) -> None:
        """Await any in-flight asynchronous node-binding rebuild task."""
        if self._nodes.rebuild_task is not None:
            await self._nodes.rebuild_task

    def detach(self) -> None:
        """Cancel any pending node rebuild and unregister all owned UI elements."""
        self._detached = True
        self._nodes.rebuild_pending = False

        if self._nodes.rebuild_task is not None and not self._nodes.rebuild_task.done():
            self._nodes.rebuild_task.cancel()

        self._nodes.rebuild_task = None
        self._timer_binding.unregister()
        self._nodes.bindings.clear()

    async def _rebuild_nodes_loop(
        self,
        nodes_getter: Callable[[], Sequence[NodeSettings]],
        status_getter: Callable[[], ConnectionStatus],
    ) -> None:
        """Coalesce and apply asynchronous node-binding rebuilds until caught up."""
        try:
            while self._nodes.rebuild_pending:
                self._nodes.rebuild_pending = False

                if not self._is_active():
                    return

                resolved_choices = await resolve_schema_choices(
                    self._context.spec.meta.node_settings
                )

                if not self._is_active():
                    return

                nodes = tuple(nodes_getter())

                if len(nodes) == len(self._nodes.bindings):
                    for node_binding, node_settings in zip(
                        self._nodes.bindings, nodes, strict=True
                    ):
                        node_binding.sync_from_schema(node_settings)

                    continue

                disabled = is_timer_offline(status_getter())
                new_bindings = _build_node_bindings(
                    self._context,
                    nodes=nodes,
                    disabled=disabled,
                    resolved_choices=resolved_choices,
                )

                _replace_node_bindings(
                    self._timer_binding,
                    self._nodes.bindings,
                    new_bindings,
                )
                self._nodes.bindings = new_bindings
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "Error rebuilding node UI bindings for timer %s (%s)",
                self._context.spec.meta.uid,
                self._context.timer_id,
            )
        finally:
            self._nodes.rebuild_task = None


def sync_timers_page_order(
    bindings: Sequence[TimerUIBinding], *, publish: bool
) -> None:
    """Reorder mapped timer root trees on the `"timers"` page."""
    ordered_trees = [binding.tree for binding in bindings if binding.registered]

    if ordered_trees:
        ctx.ui_registry.set_page_mapping_order(
            TIMERS_PAGE_NAME, ordered_trees, publish=publish
        )
