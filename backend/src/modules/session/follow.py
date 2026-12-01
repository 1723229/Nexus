"""Following one conversation for one connection: history first, then live, nothing twice and nothing missed.

The order matters.  The follower subscribes to the bus first and buffers what arrives, then reads the journal up to its end
and sends it, then sends the buffer and goes live.  A durable frame is sent only when its seq is the next one after the
last one sent, so replay and live never interleave and nothing is sent twice.  A durable frame that skips ahead means a
message was lost on the way, since Redis does not promise delivery: it is dropped and the journal is read again from the
last seq sent, which is also done every few seconds anyway.  Transient frames are best effort: a lost delta costs a typing
effect and nothing else, because the durable event that ends its item carries the whole text.

``after_seq`` is None for live only, and 0 or -1 for the whole history.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import Any

from .bus import SessionBus, bus
from .connection import ConnectionWriter
from .journal import SessionFactory, last_seq, read_events
from .protocol import durable_frame, sync_frame

logger = logging.getLogger(__name__)

PAGE = 200
CATCH_UP_SECONDS = 5.0
MAX_BUFFER = 5000  # frames held while the history is replayed; a durable one dropped here is read from the journal


class Follower:
    def __init__(
        self,
        conversation_id: int,
        writer: ConnectionWriter,
        session_factory: SessionFactory,
        *,
        source: SessionBus | None = None,
        page: int = PAGE,
    ) -> None:
        self._conversation_id = conversation_id
        self._writer = writer
        self._factory = session_factory
        self._bus = source or bus
        self._page = page
        self._buffer: list[dict[str, Any]] = []
        self._live = False
        self._unsubscribe: Callable[[], None] | None = None
        self._gap = asyncio.Event()
        self._lock = asyncio.Lock()
        self.high = 0  # the seq of the last durable event sent

    async def start(self, after_seq: int | None) -> None:
        """Subscribe, send sync and the history after after_seq, and go live.  MaxSubscribersError when the bus is full."""
        self._unsubscribe = self._bus.subscribe(self._conversation_id, self._on_frame)
        try:
            async with self._factory() as db:
                last = await last_seq(db, self._conversation_id)
            replaying = after_seq is not None
            self.high = min(max(after_seq or 0, 0), last) if replaying else last
            self._writer.offer(sync_frame(last, self.high if replaying else None))
            if replaying:
                await self._fill()
            self._go_live()
        except BaseException:
            self.stop()
            raise

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        self._buffer.clear()

    async def catch_up(self) -> None:
        """Send what the journal holds after the last seq sent."""
        async with self._lock:
            self._gap.clear()
            await self._fill()

    async def keep_up(self, interval: float = CATCH_UP_SECONDS) -> None:
        """Read what the bus did not deliver: at once when a gap is seen, and every interval seconds in any case."""
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._gap.wait(), interval)
            try:
                await self.catch_up()
            except Exception:
                logger.warning(
                    "reading the journal of conversation %s failed; trying again", self._conversation_id, exc_info=True
                )

    async def _on_frame(self, frame: dict[str, Any]) -> None:
        if self._live:
            self._route(frame)
        elif len(self._buffer) < MAX_BUFFER:
            self._buffer.append(frame)

    def _go_live(self) -> None:
        """Send the buffer and start passing frames on.  There is no await in here, so no frame can fall in between."""
        for frame in self._buffer:
            self._route(frame)
        self._buffer.clear()
        self._live = True

    def _route(self, frame: dict[str, Any]) -> None:
        if frame.get("type") == "durable":
            seq = frame["event"]["seq"]
            if seq <= self.high:
                return
            if seq > self.high + 1:
                self._gap.set()  # one was lost; the journal holds it and this one
                return
            self.high = seq
        self._writer.offer(frame)

    async def _fill(self) -> None:
        while not self._writer.overflowed.is_set():
            async with self._factory() as db:
                rows = await read_events(db, self._conversation_id, after_seq=self.high, limit=self._page)
            if not rows:
                return
            for row in rows:
                if row.seq > self.high:
                    self._writer.offer(durable_frame(row))
                    self.high = row.seq
            await asyncio.sleep(0)
