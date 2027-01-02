"""Server event serialization definitions."""

from typing import TYPE_CHECKING, Any, override

from pulsarity._core import ctx
from pulsarity._core._protobuf import ui_pb2
from pulsarity._core._protobuf.websocket_pb2 import (
    EventID,
    HeartbeatData,
    PilotAddData,
    PilotAlterData,
    PilotDeleteData,
    RaceStageData,
    WebsocketEvent,
)
from pulsarity._core.events._base import EvtPriority, ServerEventData, server_event
from pulsarity._core.permission import SystemPerms

if TYPE_CHECKING:
    from collections.abc import Set as AbstractSet

    from pulsarity._core.user_interface.elements import UIElement, UIElementTree


@server_event
class SystemHeartBeat(ServerEventData):
    """Heartbeat echo."""

    event_id = EventID.EVENT_HEARTBEAT
    priority = EvtPriority.LOW
    permission = None

    client_send_ms: float | None = None
    """Client monotonic timestamp echoed back for RTT calculation."""
    server_recv_ms: float | None = None
    """Server monotonic timestamp when the heartbeat ping was received."""
    server_send_ms: float | None = None
    """Server monotonic timestamp when the heartbeat echo was sent."""

    @override
    def serialize_message(self) -> bytes:
        if (
            self.client_send_ms is None
            and self.server_recv_ms is None
            and self.server_send_ms is None
        ):
            return super().serialize_message()

        heartbeat = HeartbeatData(
            client_send_ms=self.client_send_ms or 0.0,
            server_recv_ms=self.server_recv_ms or 0.0,
            server_send_ms=self.server_send_ms or 0.0,
        )
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            heartbeat=heartbeat,
        ).SerializeToString()


@server_event
class SystemPermissionUpdate(ServerEventData):
    """Permission update notification."""

    event_id = EventID.EVENT_PERMISSIONS_UPDATE
    priority = EvtPriority.HIGH
    permission = None


@server_event
class ServerStartup(ServerEventData):
    """System startup event."""

    event_id = EventID.EVENT_STARTUP
    priority = EvtPriority.HIGHEST
    permission = None


@server_event
class ServerShutdown(ServerEventData):
    """System shutdown event."""

    event_id = EventID.EVENT_SHUTDOWN
    priority = EvtPriority.HIGHEST
    permission = None


@server_event
class ServerRestart(ServerEventData):
    """System restart event."""

    event_id = EventID.EVENT_RESTART
    priority = EvtPriority.LOW
    permission = None


@server_event
class UIElementUpdate(ServerEventData):
    """User interface element update event."""

    event_id = EventID.EVENT_UI_ELEMENT_UPDATE
    priority = EvtPriority.LOW
    permission = None

    ui_element: UIElement[Any]
    removed: bool = False

    @override
    def is_authorized(self, scopes: AbstractSet[str]) -> bool:
        return self.ui_element.is_authorized(scopes)

    @override
    def serialize_message(self) -> bytes:
        if self.removed:
            update_data = ui_pb2.UIElementUpdate(
                element_type=self.ui_element.element_type_id,
                element_id=self.ui_element.uid,
                removed=True,
            )
        else:
            update_data = self.ui_element.to_element_update_message()

        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            ui_element_update=update_data,
        ).SerializeToString()

    @override
    def message_dump_protobuf(self) -> bytes:
        """Serialize per subscriber when content or disabled state depends on scopes."""
        if not self.removed and self.ui_element.has_per_subscriber_serialization:
            return self.serialize_message()
        return super().message_dump_protobuf()


@server_event
class UIETreeMappingUpdate(ServerEventData):
    """User interface page-to-tree mapping update event."""

    event_id = EventID.EVENT_UI_MAPPING_UPDATE
    priority = EvtPriority.LOW
    permission = None

    page_name: str
    trees: tuple[UIElementTree, ...]

    @override
    def serialize_message(self) -> bytes:
        scopes = ctx.user_permissions_ctx.get()
        element_ids = (tree.uid for tree in self.trees if tree.is_authorized(scopes))
        mapping_update = ui_pb2.UIETreeMappingUpdate(
            page_name=self.page_name,
            element_ids=element_ids,
        )
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            ui_mapping_update=mapping_update,
        ).SerializeToString()

    @override
    def message_dump_protobuf(self) -> bytes:
        """Serialize per subscriber so mapped tree IDs reflect caller permissions."""
        return self.serialize_message()


@server_event
class RaceSchedule(ServerEventData):
    """Race schedule event."""

    event_id = EventID.EVENT_RACE_SCHEDULE
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ


@server_event
class RaceStage(ServerEventData):
    """Race stage event."""

    event_id = EventID.EVENT_RACE_STAGE
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ

    stage_start_ms: float = 0.0
    """Server monotonic timestamp (ms) when staging began."""
    target_start_ms: float = 0.0
    """Server monotonic timestamp (ms) when the race is scheduled to start."""
    stage_time_sec: int = 0
    """Configured deterministic staging duration in seconds."""
    random_stage_delay_ms: int = 0
    """Configured maximum random staging delay in milliseconds."""

    @override
    def serialize_message(self) -> bytes:
        race_stage = RaceStageData(
            stage_start_ms=self.stage_start_ms,
            target_start_ms=self.target_start_ms,
            stage_time_sec=self.stage_time_sec,
            random_stage_delay_ms=self.random_stage_delay_ms,
        )
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            race_stage=race_stage,
        ).SerializeToString()


@server_event
class RaceStart(ServerEventData):
    """Race start event."""

    event_id = EventID.EVENT_RACE_START
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ


@server_event
class RaceFinish(ServerEventData):
    """Race finish event."""

    event_id = EventID.EVENT_RACE_FINISH
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ


@server_event
class RaceStop(ServerEventData):
    """Race stop event."""

    event_id = EventID.EVENT_RACE_STOP
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ


@server_event
class RacePause(ServerEventData):
    """Race pause event."""

    event_id = EventID.EVENT_RACE_PAUSE
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ


@server_event
class RaceResume(ServerEventData):
    """Race resume event."""

    event_id = EventID.EVENT_RACE_RESUME
    priority = EvtPriority.HIGHEST
    permission = SystemPerms.EVENTS_READ


@server_event
class PilotAdd(ServerEventData):
    """Pilot Add event."""

    event_id = EventID.EVENT_PILOT_ADD
    priority = EvtPriority.MEDIUM
    permission = SystemPerms.PILOTS_READ

    pilot_id: int

    @override
    def serialize_message(self) -> bytes:
        pilot_data = PilotAddData(pilot_id=self.pilot_id)
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            pilot_add=pilot_data,
        ).SerializeToString()


@server_event
class PilotAlter(ServerEventData):
    """Pilot alter event."""

    event_id = EventID.EVENT_PILOT_ALTER
    priority = EvtPriority.MEDIUM
    permission = SystemPerms.PILOTS_READ

    pilot_id: int

    @override
    def serialize_message(self) -> bytes:
        pilot_data = PilotAlterData(pilot_id=self.pilot_id)
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            pilot_alter=pilot_data,
        ).SerializeToString()


@server_event
class PilotDelete(ServerEventData):
    """Pilot delete event."""

    event_id = EventID.EVENT_PILOT_DELETE
    priority = EvtPriority.MEDIUM
    permission = SystemPerms.PILOTS_READ

    pilot_id: int

    @override
    def serialize_message(self) -> bytes:
        pilot_data = PilotDeleteData(pilot_id=self.pilot_id)
        return WebsocketEvent(
            uuid=self.uuid.bytes,
            event_id=self.event_id,
            pilot_delete=pilot_data,
        ).SerializeToString()
