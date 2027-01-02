"""System events."""

from pulsarity._core.events import client as client
from pulsarity._core.events import server as server
from pulsarity._core.events._base import (
    EvtPriority,
    client_evt_registry,
    server_evt_registry,
)
from pulsarity._core.events.broker import (
    CallbackPriority,
    EventBroker,
    SlowSubscriberError,
)

__all__ = (
    "CallbackPriority",
    "EventBroker",
    "EvtPriority",
    "SlowSubscriberError",
    "client_evt_registry",
    "server_evt_registry",
)
