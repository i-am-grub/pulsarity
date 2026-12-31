"""Tests for event base abstractions, priority ordering, and decorators."""

import uuid
from typing import TYPE_CHECKING, Any, override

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

if TYPE_CHECKING:
    from collections.abc import Generator


@pytest.fixture(name="isolated_event_id")
def _isolated_unspecified_event_id() -> Generator[EventID]:
    """Reserve EVENT_UNSPECIFIED for test-only events and restore registries after."""
    test_id = EventID.EVENT_UNSPECIFIED
    had_server = test_id in server_evt_registry
    prev_client = client_evt_registry.get(test_id)
    server_evt_registry.discard(test_id)
    client_evt_registry.pop(test_id, None)
    try:
        yield test_id
    finally:
        if had_server:
            server_evt_registry.add(test_id)
        else:
            server_evt_registry.discard(test_id)
        if prev_client is not None:
            client_evt_registry[test_id] = prev_client
        else:
            client_evt_registry.pop(test_id, None)


@pytest.mark.parametrize(
    ("higher", "lower"),
    [
        pytest.param(EvtPriority.HIGHEST, EvtPriority.HIGHER, id="highest-vs-higher"),
        pytest.param(EvtPriority.HIGHER, EvtPriority.HIGH, id="higher-vs-high"),
        pytest.param(EvtPriority.HIGH, EvtPriority.MEDIUM, id="high-vs-medium"),
        pytest.param(EvtPriority.MEDIUM, EvtPriority.LOW, id="medium-vs-low"),
        pytest.param(EvtPriority.LOW, EvtPriority.LOWER, id="low-vs-lower"),
        pytest.param(EvtPriority.LOWER, EvtPriority.LOWEST, id="lower-vs-lowest"),
    ],
)
def test_evt_priority_strict_ordering(higher: EvtPriority, lower: EvtPriority) -> None:
    """EvtPriority orders strictly from HIGHEST to LOWEST and is irreflexive."""
    assert higher < lower
    assert not (lower < higher)
    same = EvtPriority(higher.value)
    assert not (higher < same)


def test_server_event_ordering_and_protobuf_caching(
    isolated_event_id: EventID,
) -> None:
    """server_event orders by priority/FIFO and caches serialized protobuf bytes."""
    test_id = isolated_event_id

    @server_event
    class _SampleServerEvent(ServerEventData):
        event_id = test_id
        priority = EvtPriority.MEDIUM
        permission = SystemDefaultPerms.READ_WEBSOCKET

    evt1 = _SampleServerEvent()
    evt2 = _SampleServerEvent()
    assert evt1 < evt2
    assert not (evt2 < evt1)
    assert evt1.to_callback_data() == {"uuid": evt1.uuid}
    assert EvtPriority.MEDIUM.__lt__(object()) is NotImplemented
    assert evt1.__lt__(object()) is NotImplemented

    first_dump = evt1.message_dump_protobuf()
    second_dump = evt1.message_dump_protobuf()
    assert first_dump is second_dump

    decoded = WebsocketEvent.FromString(first_dump)
    assert decoded.event_id == test_id
    assert uuid.UUID(bytes=decoded.uuid) == evt1.uuid


def test_server_event_decorator_rejects_duplicate_id(
    isolated_event_id: EventID,
) -> None:
    """server_event rejects registering two classes with the same event_id."""
    test_id = isolated_event_id

    @server_event
    class _FirstServerEvent(ServerEventData):
        event_id = test_id
        priority = EvtPriority.MEDIUM
        permission = SystemDefaultPerms.READ_WEBSOCKET

    with pytest.raises(ValueError, match="already registered"):

        @server_event
        class _DuplicateServerEvent(ServerEventData):
            event_id = test_id
            priority = EvtPriority.LOW
            permission = SystemDefaultPerms.READ_WEBSOCKET


def test_server_event_decorator_rejects_non_subclass(
    isolated_event_id: EventID,
) -> None:
    """server_event rejects classes that do not inherit from ServerEventData."""

    class _NotServerEvent:
        event_id = isolated_event_id

    not_server: Any = _NotServerEvent
    with pytest.raises(TypeError, match="is not a subclass of ServerEventData"):
        server_event(not_server)


def test_client_event_decorator_registers_and_parses_ws_event(
    isolated_event_id: EventID,
) -> None:
    """client_event registers the class and parses uuid from WebsocketEvent."""
    test_id = isolated_event_id

    @client_event
    class _SampleClientEvent(ClientEventData):
        event_id = test_id
        permission = SystemDefaultPerms.WRITE_WEBSOCKET

        @override
        async def execute(self) -> None:
            return None

    assert client_evt_registry[test_id] is _SampleClientEvent

    evt_uuid = uuid.uuid4()
    ws_msg = WebsocketEvent(uuid=evt_uuid.bytes, event_id=test_id)
    parsed = _SampleClientEvent.from_ws_event(ws_msg)
    assert parsed.uuid == evt_uuid

    with pytest.raises(ValueError, match="bytes is not a 16-char string"):
        _SampleClientEvent.from_ws_event(
            WebsocketEvent(uuid=b"short", event_id=test_id)
        )


def test_client_event_decorator_rejects_duplicate_id(
    isolated_event_id: EventID,
) -> None:
    """client_event rejects registering two classes with the same event_id."""
    test_id = isolated_event_id

    @client_event
    class _FirstClientEvent(ClientEventData):
        event_id = test_id
        permission = SystemDefaultPerms.WRITE_WEBSOCKET

        @override
        async def execute(self) -> None:
            return None

    with pytest.raises(ValueError, match="already used"):

        @client_event
        class _DuplicateClientEvent(ClientEventData):
            event_id = test_id
            permission = SystemDefaultPerms.WRITE_WEBSOCKET

            @override
            async def execute(self) -> None:
                return None


def test_client_event_decorator_rejects_non_subclass(
    isolated_event_id: EventID,
) -> None:
    """client_event rejects classes that do not inherit from ClientEventData."""

    class _NotClientEvent:
        event_id = isolated_event_id

    not_client: Any = _NotClientEvent
    with pytest.raises(TypeError, match="is not a subclass of ClientEventData"):
        client_event(not_client)
