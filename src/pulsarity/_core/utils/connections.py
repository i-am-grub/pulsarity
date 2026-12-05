"""Utilities for managing connections."""

import asyncio
from types import TracebackType
from typing import TYPE_CHECKING, Self, final

if TYPE_CHECKING:
    from types import TracebackType


@final
class WebsocketConnTracker:
    """Context manager for tracking the active client websocket connections."""

    __slots__ = ("_evt", "_num_conn")

    def __init__(self) -> None:
        self._evt = asyncio.Event()
        self._evt.set()
        self._num_conn = 0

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
