"""Webserver Components."""

import logging
from importlib.resources import files
from pathlib import Path
from typing import TYPE_CHECKING, override

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.middleware.cors import CORSMiddleware
from starlette.routing import Mount
from starlette.staticfiles import StaticFiles
from starsessions import CookieStore, SessionAutoloadMiddleware, SessionMiddleware

from pulsarity._core.utils import config
from pulsarity._core.webserver import routes, websockets
from pulsarity._core.webserver._auth import PulsarityAuthBackend

if TYPE_CHECKING:
    from starlette.types import Lifespan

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


def generate_pulsarity_application(
    lifespan: Lifespan[Starlette] | None = None,
) -> Starlette:
    """Generates the Pulsarity application with CORS middleware and routing.

    The API application is mounted at `/api`, optional built documentation is
    mounted at `/docs`, and the optional frontend SPA is mounted at `/`.

    Args:
        lifespan: Optional Starlette ASGI lifespan handler.

    Returns:
        The webserver application
    """
    configs = config.config_manager

    middleware = [
        Middleware(
            CORSMiddleware,
            allow_origins=configs.webserver.origins,
            allow_methods=("GET", "POST"),
            allow_headers=("Authorization", "Content-Type"),
        ),
    ]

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

    return Starlette(
        routes=routes,
        middleware=middleware,
        lifespan=lifespan,
    )
