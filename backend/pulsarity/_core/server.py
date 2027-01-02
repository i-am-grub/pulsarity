"""Pulsarity server entry point and lifecycle management."""

import asyncio
import datetime as dt
import logging
import os
import platform
import signal
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import granian
import pulsarity_localization
from granian.constants import Interfaces
from granian.log import LogLevels
from granian.server.embed import Server
from starlette.middleware.cors import CORSMiddleware

import pulsarity
from pulsarity._core import ctx
from pulsarity._core.database.field_stores import FieldStoreRegistry
from pulsarity._core.events import EventBroker
from pulsarity._core.localization import LocalizationRegistry
from pulsarity._core.mdns import MdnsManager, get_local_ip_strings
from pulsarity._core.permission import PermissionRegistry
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
    from starlette.types import ASGIApp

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


def _generate_server() -> PulsarityServer:
    """Build the Pulsarity application from a Granian server.

    This also configures logging for the application.
    """
    configs = config.config_manager
    ssl_key, ssl_cert, ssl_ca = _resolve_ssl_files(configs)

    app: ASGIApp = application.generate_pulsarity_application()

    app = CORSMiddleware(
        app,
        allow_origins=configs.webserver.origins,
        allow_methods=("GET", "POST"),
        allow_headers=("Authorization", "Content-Type"),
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


def _init_context() -> None:
    """Populate application-wide managers and registries on ``ctx``."""
    ctx.field_registry = FieldStoreRegistry()
    ctx.auth_cache = AuthScopeCache()
    ctx.background_tasks = BackgroundTaskManager()
    ctx.compute_executor = create_compute_executor()
    ctx.event_broker = EventBroker()
    ctx.localization_registry = LocalizationRegistry()
    ctx.mdns_manager = MdnsManager()
    ctx.permission_registry = PermissionRegistry()
    ctx.race_manager = RaceManager()
    ctx.ruleset_registry = RulesetRegistry()
    ctx.timer_manager = TimerInterfaceManager()
    ctx.timer_registry = TimerRegistry()
    ctx.ui_registry = UIRegistry()


def run_server() -> int:
    """Run the default Pulsarity server.

    Returns:
        Exit status code (``0`` on normal shutdown).
    """
    Path("logs").mkdir(exist_ok=True)
    _init_context()

    asyncio.run(_server())

    if ctx.restart_app:
        logger.info("Automatically rebooting server")
        os.execv(sys.executable, [sys.executable, *sys.argv])  # noqa: S606

    return 0
