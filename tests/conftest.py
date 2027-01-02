"""Pytest default fixtures."""

import asyncio
import functools
from typing import TYPE_CHECKING

import pytest
import pytest_asyncio
from httpx2 import ASGITransport, AsyncClient
from pulsarity._core import ctx
from pulsarity._core.database import (
    Heat,
    Pilot,
    RaceClass,
    RaceEvent,
    RaceFormat,
    Round,
    Slot,
    User,
    setup_default_objects,
)
from pulsarity._core.database.field_stores import FieldStoreRegistry
from pulsarity._core.database.system import user as user_mod
from pulsarity._core.events import EventBroker
from pulsarity._core.localization import LocalizationRegistry
from pulsarity._core.mdns import MdnsManager
from pulsarity._core.permission import PermissionRegistry
from pulsarity._core.plugins import PluginManager
from pulsarity._core.race.manager import RaceManager
from pulsarity._core.race.ruleset import RulesetRegistry
from pulsarity._core.timing_interface.registry import TimerRegistry
from pulsarity._core.timing_interface.timer_manager import TimerInterfaceManager
from pulsarity._core.user_interface.registry import UIRegistry
from pulsarity._core.utils import config
from pulsarity._core.utils.asyncio import create_compute_executor
from pulsarity._core.utils.background import BackgroundTaskManager
from pulsarity._core.utils.config import PulsarityConfig
from pulsarity._core.utils.connections import WebsocketConnTracker
from pulsarity._core.webserver import application
from pulsarity._core.webserver._auth import AuthScopeCache
from pulsarity._core.webserver._rate_limit import AuthRateLimiter
from pulsarity._core.webserver.routes import auth as auth_routes
from starsessions import CookieStore, JsonSerializer
from tortoise import Tortoise

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator


_SESSION_SERIALIZER = JsonSerializer()


@functools.lru_cache(maxsize=4)
def _cached_argon2_hash(password: str) -> str:
    """Compute and cache a real Argon2 hash per session for test DB seeding."""
    return user_mod._PH.hash(password)


async def authenticate_client(client: AsyncClient, auth_id_hex: str) -> None:
    """Attach a signed StarSessions cookie for ``auth_id_hex`` to ``client``."""
    store = CookieStore(secret_key=config.config_manager.secrets.secret_key)
    payload = _SESSION_SERIALIZER.serialize({"auth_id": auth_id_hex})
    signed_cookie = await store.write("", payload, 60 * 30, 0)
    client.cookies.set("session", signed_cookie)


# Populate registries prior to test collection so top-level plugin/native imports
# that run @register_ruleset / @register_timer succeed before fixtures execute.
ctx.field_registry = FieldStoreRegistry()
ctx.localization_registry = LocalizationRegistry()
ctx.permission_registry = PermissionRegistry()
ctx.ruleset_registry = RulesetRegistry()
ctx.timer_registry = TimerRegistry()


@pytest_asyncio.fixture(autouse=True)
async def context_and_cleanup() -> AsyncGenerator[None]:
    """Set up and tear down the application context."""
    ctx.evt_loop = asyncio.get_running_loop()
    ctx.compute_executor = create_compute_executor()
    auth_routes.auth_rate_limiter = AuthRateLimiter()
    ctx.field_registry = FieldStoreRegistry()
    ctx.auth_cache = AuthScopeCache()
    ctx.background_tasks = BackgroundTaskManager()
    ctx.event_broker = EventBroker()
    ctx.localization_registry = LocalizationRegistry()
    ctx.mdns_manager = MdnsManager()
    ctx.permission_registry = PermissionRegistry()
    ctx.plugin_manager = PluginManager()
    ctx.race_manager = RaceManager()
    ctx.ruleset_registry = RulesetRegistry()
    ctx.timer_manager = TimerInterfaceManager()
    ctx.timer_registry = TimerRegistry()
    ctx.ui_registry = UIRegistry()
    ctx.ws_conn_tracker = WebsocketConnTracker()
    ctx.restart_app = False
    ctx.shutdown_app = asyncio.Event()

    yield

    await ctx.plugin_manager.shutdown()
    await ctx.mdns_manager.shutdown()
    await ctx.background_tasks.shutdown(5)
    ctx.compute_executor.shutdown(wait=True)
    ctx.auth_cache.invalidate_all()
    ctx.field_registry.clear()
    ctx.localization_registry.clear()
    ctx.permission_registry.clear()
    ctx.ruleset_registry.clear()
    ctx.timer_registry.clear()
    ctx.ui_registry.clear()


@pytest_asyncio.fixture(name="database_init")
async def _database_init() -> AsyncGenerator[None]:
    """Establish the in-memory test database connections."""
    await Tortoise.init(
        {
            "connections": {
                "system": {
                    "engine": "tortoise.backends.sqlite",
                    "credentials": {"file_path": ":memory:"},
                },
                "event": {
                    "engine": "tortoise.backends.sqlite",
                    "credentials": {"file_path": ":memory:"},
                },
            },
            "apps": {
                "system": {
                    "models": ["pulsarity._core.database.system"],
                    "default_connection": "system",
                },
                "event": {
                    "models": ["pulsarity._core.database.event"],
                    "default_connection": "event",
                },
            },
            "use_tz": False,
            "timezone": "UTC",
        }
    )
    await Tortoise.generate_schemas()

    async def _fast_seed_hash(password: str) -> str:
        return _cached_argon2_hash(password)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(user_mod, "_generate_hash", _fast_seed_hash)
        await setup_default_objects()

    yield

    await Tortoise.close_connections()


@pytest_asyncio.fixture(name="client")
async def unauthenticated_client(database_init: None) -> AsyncGenerator[AsyncClient]:
    """Generate an unauthenticated HTTP test client."""
    _ = database_init
    transport = ASGITransport(app=application.generate_api_application())
    async with AsyncClient(
        transport=transport, base_url="https://localhost"
    ) as client_:
        yield client_


@pytest.fixture(name="user_creds")
def default_user_creds() -> tuple[str, str]:
    """Generate default authentication credentials."""
    configs = PulsarityConfig()
    return configs.secrets.default_username, configs.secrets.default_password


@pytest_asyncio.fixture(name="authed_client")
async def _authenticated_client(
    client: AsyncClient, user_creds: tuple[str, str]
) -> AsyncClient:
    """Generate an authenticated HTTP test client."""
    user = await User.get(username=user_creds[0])
    await authenticate_client(client, user.auth_id.hex)

    return client


@pytest_asyncio.fixture(name="limited_schedule")
async def _limited_schedule(database_init: None) -> RaceFormat:
    """Create a limited-time race format with overtime."""
    _ = database_init
    return await RaceFormat.create(
        name="limited_schedule",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=2,
        overtime_sec=1,
        ruleset_id="foo-bar",
    )


@pytest_asyncio.fixture(name="limited_no_ot_schedule")
async def _limited_no_ot_schedule(database_init: None) -> RaceFormat:
    """Create a limited-time race format without overtime."""
    _ = database_init
    return await RaceFormat.create(
        name="limited_no_ot_schedule",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=False,
        race_time_sec=2,
        overtime_sec=0,
        ruleset_id="foo-bar",
    )


@pytest_asyncio.fixture(name="unlimited_schedule")
async def _unlimited_schedule(database_init: None) -> RaceFormat:
    """Create an unlimited-time race format."""
    _ = database_init
    return await RaceFormat.create(
        name="unlimited_schedule",
        stage_time_sec=1,
        random_stage_delay=0,
        unlimited_time=True,
        race_time_sec=2,
        overtime_sec=1,
        ruleset_id="foo-bar",
    )


@pytest_asyncio.fixture(name="basic_event")
async def _basic_event(database_init: None) -> RaceEvent:
    """Create a basic race event."""
    _ = database_init
    return await RaceEvent.create(name_="Test Event")


@pytest_asyncio.fixture(name="basic_raceclass")
async def _basic_raceclass(
    basic_event: RaceEvent, limited_schedule: RaceFormat
) -> RaceClass:
    """Create a basic race class under the default event."""
    async with RaceClass.lock:
        value = await basic_event.get_next_raceclass_num()
        return await RaceClass.create(
            name_="Test RaceClass",
            event=basic_event,
            raceclass_num=value,
            raceformat=limited_schedule,
        )


@pytest_asyncio.fixture(name="basic_round")
async def _basic_round(basic_raceclass: RaceClass) -> Round:
    """Create a basic round under the default race class."""
    async with Round.lock:
        value = await basic_raceclass.get_next_round_num()
        return await Round.create(raceclass=basic_raceclass, round_num=value)


@pytest_asyncio.fixture(name="basic_heat")
async def _basic_heat(basic_round: Round) -> Heat:
    """Create a basic heat under the default round."""
    async with Heat.lock:
        value = await basic_round.get_next_heat_num()
        return await Heat.create(round=basic_round, heat_num=value)


@pytest_asyncio.fixture(name="basic_slot")
async def _basic_slot(basic_heat: Heat) -> Slot:
    """Create a basic slot with a pilot under the default heat."""
    pilot = await Pilot.create(callsign="foo")
    return await Slot.create(heat=basic_heat, index=0, pilot=pilot)
