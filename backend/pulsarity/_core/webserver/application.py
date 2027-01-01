"""Webserver Components."""

import asyncio
import contextlib
import itertools
import logging
from importlib.resources import files
from pathlib import Path
from typing import Any, override

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles
from starsessions import CookieStore, SessionAutoloadMiddleware, SessionMiddleware
from tortoise import Tortoise
from tortoise.contrib.starlette import register_tortoise

from pulsarity import _native
from pulsarity._core import ctx, database
from pulsarity._core.database.field_stores import EntityTarget
from pulsarity._core.events.server import ServerShutdown, ServerStartup, SystemHeartBeat
from pulsarity._core.fields import get_field_specs
from pulsarity._core.localization import LocalizationKey
from pulsarity._core.utils import config
from pulsarity._core.webserver import routes, websockets
from pulsarity._core.webserver._auth import PulsarityAuthBackend

logger = logging.getLogger(__name__)


class SPAStaticFiles(StaticFiles):
    """Staticfiles for single-page-apps.

    Wraps the base `lookup_path` to fallback to the root `index.html`.
    """

    @override
    def lookup_path(self, path: str):
        full_path, stat_result = super().lookup_path(path)
        if stat_result is None:
            return super().lookup_path("./index.html")

        return full_path, stat_result


def generate_api_application() -> Starlette:
    """Generates the api and timing application with session and context middleware.

    Returns:
        The api application object
    """
    configs = config.config_manager

    middleware = [
        Middleware(
            SessionMiddleware,
            store=CookieStore(secret_key=configs.secrets.secret_key),
            cookie_https_only=configs.webserver.using_ssl,
            rolling=True,
            lifetime=60 * 30,
            cookie_same_site="strict",
        ),
        Middleware(SessionAutoloadMiddleware),
        Middleware(AuthenticationMiddleware, backend=PulsarityAuthBackend()),
    ]

    return Starlette(
        routes=routes.ROUTES + websockets.ROUTES,
        middleware=middleware,
    )


def generate_pulsarity_application() -> Starlette:
    """Generates the Pulsarity application with CORS middleware and routing.

    The API application is mounted at `/api`, optional built documentation is
    mounted at `/docs`, and the optional frontend SPA is mounted at `/`.

    Returns:
        The webserver application
    """
    routes = [
        Mount(path="/api", app=generate_api_application(), name="api"),
    ]

    try:
        docs_app = StaticFiles(
            directory=Path(files("pulsarity") / "docs"),  # ty: ignore[invalid-argument-type]
            html=True,
        )

    except RuntimeError:
        msg = (
            "Servable documentation files were not found at pulsarity.docs. "
            "Documentation will not be served at /docs."
        )
        logger.warning(msg)

    else:
        routes.append(Mount(path="/docs", app=docs_app, name="docs"))

    try:
        spa_app = SPAStaticFiles(
            directory=Path(files("pulsarity") / "frontend"),  # ty: ignore[invalid-argument-type]
            html=True,
        )

    except RuntimeError:
        msg = (
            "Servable front-end files were not found at pulsarity.frontend. "
            "The application will run headless."
        )
        logger.warning(msg)

    else:
        routes.append(Mount(path="/", app=spa_app, name="root"))

    app = Starlette(
        routes=routes,
        lifespan=lifespan,
    )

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

    return app


async def heartbeat_coroutine():
    """Publish a heartbeat event at 15 second intervals."""
    evt = asyncio.Event()

    for i in itertools.count(start=ctx.evt_loop.time(), step=15.0):
        ctx.evt_loop.call_at(i, evt.set)
        await evt.wait()
        evt.clear()

        ctx.event_broker.publish(SystemHeartBeat())
        logger.debug("Server heartbeat...")


@contextlib.asynccontextmanager
async def lifespan(_app: Starlette):
    """Startup and shutdown procedures for the webserver.

    The states created during the startup phase of the lifespan
    can be propagated to the request via the `ContextState` dictionary.
    """
    logger.info("Starting application")

    await database.setup_default_objects()

    logger.debug("Using databases: %s", tuple(Tortoise.apps))
    logger.info("Database connections started")

    heartbeat_task = ctx.evt_loop.create_task(
        heartbeat_coroutine(),
        name="heartbeat_task",
    )

    await server_starup_workflow()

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


def _warn_if_missing_key(
    owner: str, key_name: str, key: LocalizationKey | None
) -> None:
    """Log a warning when `key` is set and missing from the `en-us` pack."""
    if key is not None and not ctx.localization_registry.has_default_message(key):
        logger.warning(
            "%s references missing en-us %s '%s'",
            owner,
            key_name,
            key.qualified,
        )


def _warn_missing_schema_keys(owner: str, schema: type[Any]) -> None:
    """Log warnings for `@field_schema` fields missing `en-us` keys."""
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


async def server_starup_workflow() -> None:
    """Startup workflow."""
    _native.import_all_submodules()
    await database.sync_permissions()
    await ctx.ui_registry.hydrate_pending_bindings()
    await ctx.mdns_manager.start()
    ctx.timer_manager.start()
    await ctx.timer_manager.restore_timers()
    await ctx.event_broker.trigger(ServerStartup())
    _warn_missing_localization_keys()


async def server_shutdown_workflow() -> None:
    """Shutdown workflow."""
    await ctx.event_broker.trigger(ServerShutdown())
    await ctx.timer_manager.shutdown()
    await ctx.mdns_manager.shutdown()
    await ctx.background_tasks.shutdown(5)
