"""100%-coverage unit tests for event base abstractions and decorators."""

import uuid
from typing import Any, override

import pytest
from pulsarity._core._protobuf.websocket_pb2 import EventID, WebsocketEvent
from pulsarity._core.database.permission import SystemDefaultPerms
from pulsarity._core.events._base import (
    ClientEventData,
    EvtPriority,
    ServerEventData,
    client_event,
    client_evt_registry,
    server_event,
    server_evt_registry,
)


def test_evt_priority_ordering() -> None:
    """Verify EvtPriority compares strictly by numeric priority value."""
    assert EvtPriority.HIGHEST < EvtPriority.HIGHER
    assert EvtPriority.HIGH < EvtPriority.MEDIUM
    assert EvtPriority.MEDIUM < EvtPriority.LOW
    assert not (EvtPriority.LOWEST < EvtPriority.HIGHEST)


def test_server_event_decorator_validation_and_caching() -> None:
    """Verify server_event rejects bad classes and caches serialized bytes."""
    test_id = EventID.EVENT_UNSPECIFIED
    other_id = EventID.EVENT_PILOT_ALTER
    server_evt_registry.discard(test_id)
    server_evt_registry.discard(other_id)
    try:

        @server_event
        class _SampleServerEvent(ServerEventData):
            event_id = test_id
            priority = EvtPriority.MEDIUM
            permission = SystemDefaultPerms.READ_WEBSOCKET

        evt1 = _SampleServerEvent()
        evt2 = _SampleServerEvent()
        assert evt1 < evt2

        first_dump = evt1.message_dump_protobuf()
        second_dump = evt1.message_dump_protobuf()
        assert first_dump is second_dump

        decoded = WebsocketEvent.FromString(first_dump)
        assert decoded.event_id == test_id
        assert uuid.UUID(bytes=decoded.uuid) == evt1.uuid

        with pytest.raises(ValueError, match="already registered"):

            @server_event
            class _DuplicateServerEvent(ServerEventData):
                event_id = test_id
                priority = EvtPriority.LOW
                permission = SystemDefaultPerms.READ_WEBSOCKET

        class _NotServerEvent:
            event_id = other_id

        not_server: Any = _NotServerEvent
        with pytest.raises(TypeError, match="is not a subclass of ServerEventData"):
            server_event(not_server)
    finally:
        server_evt_registry.discard(test_id)
        server_evt_registry.discard(other_id)


def test_client_event_decorator_validation_and_from_ws_event() -> None:
    """Verify client_event registration, parsing, and duplicate/non-subclass errors."""
    test_id = EventID.EVENT_UNSPECIFIED
    other_id = EventID.EVENT_PILOT_ALTER
    client_evt_registry.pop(test_id, None)
    client_evt_registry.pop(other_id, None)
    try:

        @client_event
        class _SampleClientEvent(ClientEventData):
            event_id = test_id
            permission = SystemDefaultPerms.WRITE_WEBSOCKET

            @override
            async def execute(self) -> None:
                return None

        evt_uuid = uuid.uuid4()
        ws_msg = WebsocketEvent(uuid=evt_uuid.bytes, event_id=test_id)
        parsed = _SampleClientEvent.from_ws_event(ws_msg)
        assert parsed.uuid == evt_uuid

        with pytest.raises(ValueError, match="already used"):

            @client_event
            class _DuplicateClientEvent(ClientEventData):
                event_id = test_id
                permission = SystemDefaultPerms.WRITE_WEBSOCKET

                @override
                async def execute(self) -> None:
                    return None

        class _NotClientEvent:
            event_id = other_id

        not_client: Any = _NotClientEvent
        with pytest.raises(TypeError, match="is not a subclass of ClientEventData"):
            client_event(not_client)
    finally:
        client_evt_registry.pop(test_id, None)
        client_evt_registry.pop(other_id, None)
