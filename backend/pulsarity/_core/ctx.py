"""Application context managment."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from typing import TYPE_CHECKING

from pulsarity._core.utils.connections import WebsocketConnTracker
from pulsarity._core.utils.env import EnvironmentType

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop
    from collections.abc import Set as AbstractSet
    from concurrent.futures import ThreadPoolExecutor

    from pulsarity._core.database.field_stores import FieldStoreRegistry
    from pulsarity._core.events import EventBroker
    from pulsarity._core.localization import LocalizationRegistry
    from pulsarity._core.mdns import MdnsManager
    from pulsarity._core.permission import PermissionRegistry
    from pulsarity._core.plugins.manager import PluginManager
    from pulsarity._core.race.manager import RaceManager
    from pulsarity._core.race.ruleset import RulesetRegistry
    from pulsarity._core.timing_interface.registry import TimerRegistry
    from pulsarity._core.timing_interface.timer_manager import TimerInterfaceManager
    from pulsarity._core.user_interface.registry import UIRegistry
    from pulsarity._core.utils.background import BackgroundTaskManager
    from pulsarity._core.webserver._auth import (
        AuthScopeCache,
        PulsarityRequest,
        PulsarityWebsocket,
    )


# These values should be populated immediately by the application on startup
auth_cache: AuthScopeCache
background_tasks: BackgroundTaskManager
compute_executor: ThreadPoolExecutor
evt_loop: AbstractEventLoop
event_broker: EventBroker
mdns_manager: MdnsManager
plugin_manager: PluginManager
race_manager: RaceManager
timer_manager: TimerInterfaceManager

# Registries
field_registry: FieldStoreRegistry
localization_registry: LocalizationRegistry
permission_registry: PermissionRegistry
ruleset_registry: RulesetRegistry
timer_registry: TimerRegistry
ui_registry: UIRegistry


# Shared aux application variables
env = EnvironmentType.get_env_type()
restart_app: bool = False
shutdown_app = asyncio.Event()
ws_conn_tracker = WebsocketConnTracker()


# Context values will be populated as needed (typically for http/ws requests)
request_ctx: ContextVar[PulsarityRequest] = ContextVar("request_ctx")
websocket_ctx: ContextVar[PulsarityWebsocket] = ContextVar("websocket_ctx")
user_permissions_ctx: ContextVar[AbstractSet[str]] = ContextVar("user_permissions_ctx")
