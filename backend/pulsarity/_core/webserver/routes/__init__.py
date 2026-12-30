"""HTTP REST API route definitions grouped by domain."""

from typing import TYPE_CHECKING

from pulsarity._core.webserver.routes import auth, race, raceformat, timers, ui

if TYPE_CHECKING:
    from starlette.routing import BaseRoute

ROUTES: list[BaseRoute] = [
    *auth.ROUTES,
    *race.ROUTES,
    *ui.ROUTES,
    *timers.ROUTES,
    *raceformat.ROUTES,
]
