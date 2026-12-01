"""The outgoing side of one websocket: frames in order, from a queue bounded in bytes.

A client that reads more slowly than frames arrive would otherwise make the server hold all of them.  The queue is bounded
by the bytes it holds; past the limit it stops taking frames and says so through ``overflowed``, and the connection closes
with 1013.  Nothing durable is lost by that: the client connects again with the last ``seq`` it saw and reads the rest from
the journal.  The limit is provisional, to be set from measured traffic.

A frame larger than MAX_FRAME_BYTES is not sent as it is.  A durable one goes without its payload and says it was
truncated; a transient one is dropped, since the durable event that ends its item carries the whole text.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from .protocol import MAX_FRAME_BYTES, encode

logger = logging.getLogger(__name__)

MAX_PENDING_BYTES = 16 * 1024 * 1024  # provisional: to be set from measured traffic


class ConnectionWriter:
    def __init__(self, send: Callable[[str], Awaitable[None]], *, max_pending: int = MAX_PENDING_BYTES) -> None:
        self._send = send
        self._max_pending = max_pending
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._pending = 0
        self.overflowed = asyncio.Event()

    @property
    def pending(self) -> int:
        """The characters queued and not yet sent."""
        return self._pending

    def offer(self, frame: dict[str, Any]) -> bool:
        """Queue a frame; False when the client is too far behind to take it."""
        if self.overflowed.is_set():
            return False
        text: str | None = encode(frame)
        if text is not None and len(text) > MAX_FRAME_BYTES:
            text = self._shrunk(frame)
        if text is None:
            return True
        if self._pending + len(text) > self._max_pending:
            self.overflowed.set()
            return False
        self._pending += len(text)
        self._queue.put_nowait(text)
        return True

    @staticmethod
    def _shrunk(frame: dict[str, Any]) -> str | None:
        if frame.get("type") != "durable":
            logger.warning("a transient frame larger than %s bytes was dropped", MAX_FRAME_BYTES)
            return None
        event = {**frame["event"], "payload": None}
        return encode({**frame, "event": event, "truncated": True})

    async def run(self) -> None:
        """Send what is queued, in order, until finish is called."""
        while True:
            text = await self._queue.get()
            if text is None:
                return
            self._pending -= len(text)
            await self._send(text)

    def finish(self) -> None:
        """End run once the frames queued so far have been sent."""
        self._queue.put_nowait(None)
