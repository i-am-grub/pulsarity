"""Pulsarity server entry point and lifecycle management."""

import asyncio
import contextlib
import datetime as dt
import itertools
import logging
import os
import platform
import signal
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import granian
import pulsarity_localization
from granian.constants import Interfaces
from granian.log import LogLevels
from granian.server.embed import Server
from tortoise import Tortoise
from tortoise.contrib.starlette import register_tortoise

import pulsarity
from pulsarity import _native
from pulsarity._core import ctx, database
from pulsarity._core.database.field_stores import EntityTarget, FieldStoreRegistry
from pulsarity._core.events import EventBroker
from pulsarity._core.events.server import ServerShutdown, ServerStartup, SystemHeartBeat
from pulsarity._core.fields import get_field_specs
from pulsarity._core.localization import LocalizationKey, LocalizationRegistry
from pulsarity._core.mdns import MdnsManager, get_local_ip_strings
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
from pulsarity._core.utils.crypto import (
    ensure_self_signed_certs,
    resolve_cert_reference_time,
)
from pulsarity._core.webserver import application
from pulsarity._core.webserver._auth import AuthScopeCache

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from starlette.applications import Starlette

    from pulsarity._core.utils.config import PulsarityConfig

logger = logging.getLogger(__name__)


class PulsarityServer(Server):
    """Pulsarity ASGI webserver."""

    async def shutdown_server(self) -> None:
        """Cleanly shutdown the webserver.

        This method will shutdown parts of the server
        that can not be cleaned up before the
        Granian server is signalled to shutdown.
        """
        await ctx.ws_conn_tracker.wait_all_closed()
        self.stop()


def _signal_shutdown(*_) -> None:
    """Set the event to shutdown the server gracefully."""
    ctx.shutdown_app.set()
    logger.debug("Server shutdown signaled")


def _resolve_ssl_files(
    configs: PulsarityConfig,
) -> tuple[Path | None, Path | None, Path | None]:
    """Return ``(ssl_key, ssl_cert, ssl_ca)`` paths, generating certs if enabled."""
    if not configs.webserver.self_signed_certs:
        return (
            configs.webserver.key_file,
            configs.webserver.cert_file,
            configs.webserver.ca_cert_file,
        )

    ca_key, ca_cert, ssl_key, ssl_cert = configs.webserver.resolved_cert_paths()
    dns_names = (f"{configs.mdns_hostname}.local",)
    local_ips = get_local_ip_strings(configs.webserver.host)
    raw_now = dt.datetime.now(dt.UTC)
    ref_now = resolve_cert_reference_time(
        raw_now,
        configs.general.last_modified_time,
    )

    if ref_now > raw_now:
        logger.warning(
            "System clock (%s) is behind config last_modified_time (%s); "
            "using %s for TLS certificate checks",
            raw_now,
            configs.general.last_modified_time,
            ref_now,
        )

    ensure_self_signed_certs(
        ca_key,
        ca_cert,
        ssl_key,
        ssl_cert,
        dns_names=dns_names,
        ip_addresses=local_ips,
        now=ref_now,
    )

    return ssl_key, ssl_cert, ca_cert


async def heartbeat_coroutine() -> None:
    """Publish a heartbeat event at 15 second intervals."""
    evt = asyncio.Event()

    for i in itertools.count(start=ctx.evt_loop.time(), step=15.0):
        ctx.evt_loop.call_at(i, evt.set)
        await evt.wait()
        evt.clear()

        ctx.event_broker.publish(SystemHeartBeat())
        logger.debug("Server heartbeat...")


def _warn_if_missing_key(
    owner: str, key_name: str, key: LocalizationKey | None
) -> None:
    """Log a warning when ``key`` is set and missing from the ``en-us`` pack."""
    if key is not None and not ctx.localization_registry.has_default_message(key):
        logger.warning(
            "%s references missing en-us %s '%s'",
            owner,
            key_name,
            key.qualified,
        )


def _warn_missing_schema_keys(owner: str, schema: type[Any]) -> None:
    """Log warnings for ``@field_schema`` fields missing ``en-us`` keys."""
    for field_name, spec in get_field_specs(schema).items():
        field_owner = f"{owner} field '{field_name}'"

        if isinstance(spec.display_name, LocalizationKey):
            _warn_if_missing_key(field_owner, "display_name_key", spec.display_name)

        if isinstance(spec.description, LocalizationKey):
            _warn_if_missing_key(field_owner, "description_key", spec.description)


def _warn_missing_localization_keys() -> None:
    """Log warnings for registered rulesets, timers, schemas, or pages."""
    for ruleset in ctx.ruleset_registry.list_registered():
        meta = ruleset.__meta__
        owner = f"Ruleset '{meta.uid}'"
        _warn_if_missing_key(owner, "display_name_key", meta.display_name_key)
        _warn_if_missing_key(owner, "description_key", meta.description_key)
        _warn_missing_schema_keys(owner, meta.fields)

    for spec in ctx.timer_registry.list_registered():
        meta = spec.meta
        owner = f"Timer '{meta.uid}'"
        _warn_if_missing_key(owner, "display_name_key", meta.display_name_key)
        _warn_if_missing_key(owner, "description_key", meta.description_key)
        _warn_missing_schema_keys(f"{owner} config", meta.config_fields)
        _warn_missing_schema_keys(f"{owner} settings", meta.timer_settings)
        _warn_missing_schema_keys(f"{owner} node", meta.node_settings)

        for action in (*spec.timer_actions.values(), *spec.node_actions.values()):
            action_owner = f"{owner} action '{action.uid}'"
            _warn_if_missing_key(
                action_owner, "display_name_key", action.display_name_key
            )
            _warn_if_missing_key(
                action_owner, "description_key", action.description_key
            )

    for perm_spec in ctx.permission_registry.specs.values():
        perm_owner = f"Permission '{perm_spec.key}'"
        _warn_if_missing_key(perm_owner, "label_key", perm_spec.label_key)
        _warn_if_missing_key(perm_owner, "description_key", perm_spec.description_key)

    for sys_info in ctx.field_registry.list_system_schemas():
        _warn_missing_schema_keys(
            f"SystemSettings '{sys_info.namespace}'", sys_info.schema
        )

    for target in EntityTarget:
        for ent_info in ctx.field_registry.list_entity_schemas(target):
            _warn_missing_schema_keys(
                f"EntityFields ({target}, '{ent_info.namespace}')", ent_info.schema
            )

    for page in ctx.ui_registry.pages:
        _warn_if_missing_key(f"UIPage '{page.name}'", "title_key", page.title_key)


async def server_startup_workflow() -> None:
    """Run server startup initialization across native plugins and managers."""
    _native.import_all_submodules()
    await ctx.plugin_manager.startup()
    await database.sync_permissions()
    await ctx.ui_registry.hydrate_pending_bindings()
    await ctx.mdns_manager.start()
    ctx.timer_manager.start()
    await ctx.timer_manager.restore_timers()
    await ctx.event_broker.trigger(ServerStartup())
    _warn_missing_localization_keys()


async def server_shutdown_workflow() -> None:
    """Run ordered server shutdown across events, plugins, timers, mDNS, and tasks."""
    await ctx.event_broker.trigger(ServerShutdown())
    await ctx.plugin_manager.shutdown()
    await ctx.timer_manager.shutdown()
    await ctx.mdns_manager.shutdown()
    await ctx.background_tasks.shutdown(5)


@contextlib.asynccontextmanager
async def lifespan(_app: Starlette) -> AsyncGenerator[None]:
    """Manage server startup and shutdown procedures across ASGI lifespan."""
    logger.info("Starting application")

    await database.setup_default_objects()

    logger.debug("Using databases: %s", tuple(Tortoise.apps))
    logger.info("Database connections started")

    heartbeat_task = ctx.evt_loop.create_task(
        heartbeat_coroutine(),
        name="heartbeat_task",
    )

    await server_startup_workflow()

    logger.info("Application startup completed")

    yield

    logger.info("Stopping application")

    heartbeat_task.cancel()

    try:
        await server_shutdown_workflow()
    finally:
        with contextlib.suppress(asyncio.CancelledError):
            await heartbeat_task

        ctx.compute_executor.shutdown(wait=True)

    logger.info("Database connections closed")

    logger.info("Application shutdown completed")


def _generate_server() -> PulsarityServer:
    """Build the Pulsarity application from a Granian server.

    This also configures logging for the application.
    """
    configs = config.config_manager
    ssl_key, ssl_cert, ssl_ca = _resolve_ssl_files(configs)

    app = application.generate_pulsarity_application(lifespan=lifespan)

    register_tortoise(
        app,
        config={
            "connections": config.get_sqlite_config(),
            "apps": {
                "system": {
                    "models": ["pulsarity._core.database.system"],
                    "default_connection": "system_db",
                },
                "event": {
                    "models": ["pulsarity._core.database.event"],
                    "default_connection": "event_db",
                },
            },
            "use_tz": False,
            "timezone": "UTC",
        },
        generate_schemas=True,
    )

    return PulsarityServer(
        app,
        address=configs.webserver.host,
        port=configs.webserver.port,
        interface=Interfaces.ASGI,
        log_level=LogLevels.info,
        log_dictconfig=config.generate_logging_config(configs.general.debug),
        ssl_key=ssl_key,
        ssl_cert=ssl_cert,
        ssl_key_password=configs.webserver.key_password,
        ssl_ca=ssl_ca,
    )


async def _server() -> None:
    """The Pulsarity webserver coroutine."""
    ctx.evt_loop = loop = asyncio.get_running_loop()

    if sys.platform == "win32":
        signal.signal(signal.Signals.SIGINT, _signal_shutdown)
        signal.signal(signal.Signals.SIGTERM, _signal_shutdown)
    else:
        loop.add_signal_handler(signal.Signals.SIGINT, _signal_shutdown)
        loop.add_signal_handler(signal.Signals.SIGTERM, _signal_shutdown)

    server = _generate_server()

    logger.info("Platform: %s", platform.platform())
    logger.info("CPU count: %s", os.cpu_count())
    logger.info("Python Version: %s", platform.python_version())
    logger.info("Environment Flags: %s", ctx.env.value)
    logger.debug("Granian server: %s", granian.__version__)
    logger.info("Pulsarity application: %s", pulsarity.__version__)
    logger.info("Pulsarity localization: %s", pulsarity_localization.__version__)

    async with asyncio.TaskGroup() as tg:
        tg.create_task(server.serve())

        await ctx.shutdown_app.wait()

        logger.info("Server shutdown signaled")

        await server.shutdown_server()

    logger.info("Server shutdown completed")


def _init_context(*, no_plugins: bool = False) -> None:
    """Populate application-wide managers and registries on ``ctx``."""
    ctx.field_registry = FieldStoreRegistry()
    ctx.auth_cache = AuthScopeCache()
    ctx.background_tasks = BackgroundTaskManager()
    ctx.compute_executor = create_compute_executor()
    ctx.event_broker = EventBroker()
    ctx.localization_registry = LocalizationRegistry()
    ctx.mdns_manager = MdnsManager()
    ctx.permission_registry = PermissionRegistry()
    ctx.plugin_manager = PluginManager(
        data_dir=config.config_manager.plugins.data_dir,
        enabled=not no_plugins,
    )
    ctx.race_manager = RaceManager()
    ctx.ruleset_registry = RulesetRegistry()
    ctx.timer_manager = TimerInterfaceManager()
    ctx.timer_registry = TimerRegistry()
    ctx.ui_registry = UIRegistry()


def run_server(*, no_plugins: bool = False) -> int:
    """Run the default Pulsarity server.

    Args:
        no_plugins: Skip external plugin discovery and loading when ``True``.

    Returns:
        Exit status code (``0`` on normal shutdown).
    """
    Path("logs").mkdir(exist_ok=True)
    _init_context(no_plugins=no_plugins)

    asyncio.run(_server())

    if ctx.restart_app:
        logger.info("Automatically rebooting server")
        os.execv(sys.executable, [sys.executable, *sys.argv])  # noqa: S606

    return 0
