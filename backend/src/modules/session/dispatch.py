"""Running a queued turn in this process.

``start`` runs a turn as a task of its own.  The task is kept here until it ends, so it cannot be collected midway,
this process never runs one turn twice at once, and the app can wait for the turns or cancel them when it stops.  What
keeps two processes from running one turn is the claim in the database; this only keeps one process tidy.

A turn cut off by ``stop`` is not ended by anyone.  Its lease runs out and the turn is reclaimed as failed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from ...infrastructure.composition import Lifecycle
from ...infrastructure.database.session import get_session_factory
from .actor import SessionActor
from .bus import ConversationSink

logger = logging.getLogger(__name__)

RunTurn = Callable[[int], Awaitable[None]]


class LocalTurns:
    def __init__(self, run: RunTurn) -> None:
        self._run = run
        self._tasks: dict[int, asyncio.Task[None]] = {}

    def start(self, turn_id: int) -> bool:
        """Run the turn as a task of this process; False when this process is already running it."""
        current = self._tasks.get(turn_id)
        if current is not None and not current.done():
            return False
        task = asyncio.create_task(self._guarded(turn_id), name=f"turn-{turn_id}")
        self._tasks[turn_id] = task
        task.add_done_callback(lambda done: self._forget(turn_id, done))
        return True

    def running(self) -> list[int]:
        return sorted(self._tasks)

    async def wait(self) -> None:
        """Wait until every turn started so far has ended."""
        pending = list(self._tasks.values())
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def stop(self) -> None:
        """Cancel the turns that are running and wait for them to be gone."""
        pending = list(self._tasks.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _guarded(self, turn_id: int) -> None:
        try:
            await self._run(turn_id)
        except Exception:
            logger.exception("turn %s failed outside the actor", turn_id)

    def _forget(self, turn_id: int, done: asyncio.Task[None]) -> None:
        if self._tasks.get(turn_id) is done:
            del self._tasks[turn_id]


_local: LocalTurns | None = None


def default_turns() -> LocalTurns:
    """The runner of this process, made on first use: an actor on the application's own database sessions."""
    global _local
    if _local is None:
        _local = LocalTurns(SessionActor(get_session_factory(), sink_for=ConversationSink).run)
    return _local


async def stop_local_turns() -> None:
    """Cancel the turns this process is running; their leases run out and they are reclaimed as failed."""
    if _local is not None:
        await _local.stop()


lifecycle = Lifecycle("session", shutdown=(stop_local_turns,))
