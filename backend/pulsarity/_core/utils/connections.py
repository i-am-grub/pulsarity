"""Utilities for managing active WebSocket connections."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from typing import TYPE_CHECKING, Protocol, Self, final

if TYPE_CHECKING:
    from collections.abc import Generator
    from types import TracebackType
    from uuid import UUID


class ManagedWebSocket(Protocol):
    """Protocol for an active WebSocket connection managed across scope changes."""

    @property
    def auth_id(self) -> UUID | None:
        """Authenticated user UUID, or ``None`` for guest connections."""
        ...

    @property
    def is_duplex(self) -> bool:
        """Whether this connection uses the bidirectional duplex endpoint."""
        ...

    @property
    def current_scopes(self) -> frozenset[str]:
        """Current effective permission scopes held by this connection."""
        ...

    def update_scopes(self, scopes: frozenset[str]) -> None:
        """Update the live permission scopes enforced on this connection."""
        ...

    def revoke(self) -> None:
        """Signal the connection to terminate due to permission revocation."""
        ...

    async def notify_permissions_updated(self) -> None:
        """Notify the connected client that its effective permissions changed."""
        ...


@final
class WebsocketConnTracker:
    """Context manager tracking active WebSocket connections and shutdown drain."""

    __slots__ = ("_connections", "_evt", "_num_conn")

    def __init__(self) -> None:
        self._evt = asyncio.Event()
        self._evt.set()
        self._num_conn = 0
        self._connections: set[ManagedWebSocket] = set()

    @property
    def active_connections(self) -> tuple[ManagedWebSocket, ...]:
        """Snapshot of currently tracked active WebSocket connections."""
        return tuple(self._connections)

    @contextmanager
    def track(self, conn: ManagedWebSocket) -> Generator[None]:
        """Register ``conn`` while active and count it toward graceful drain."""
        self._connections.add(conn)

        try:
            with self:
                yield
        finally:
            self._connections.discard(conn)

    def __enter__(self) -> Self:
        self._num_conn += 1
        self._evt.clear()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        self._num_conn -= 1
        if not self._num_conn:
            self._evt.set()

    async def wait_all_closed(self) -> None:
        """Wait for all websocket connections to close."""
        await self._evt.wait()
