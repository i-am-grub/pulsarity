"""System events."""

from pulsarity._core.events import client as client
from pulsarity._core.events import server as server
from pulsarity._core.events._base import (
    EvtPriority,
    client_evt_registry,
    server_evt_registry,
)
from pulsarity._core.events.broker import EventBroker, SlowSubscriberError

__all__ = (
    "EventBroker",
    "EvtPriority",
    "SlowSubscriberError",
    "client_evt_registry",
    "server_evt_registry",
)
