"""Supervision of a turn while its worker runs it: keep the lease, notice a cancel request, notice a lost lease.

The worker holds a turn by its lease, which runs out when the worker stops heartbeating, and anybody may ask for the
turn to be cancelled by setting a flag on its row.  A supervisor is the worker's ears for both.  It runs beside the
turn, extends the lease every ``heartbeat_every`` seconds, reads the cancel flag every ``poll`` seconds and tells the
worker through two events.  ``cancel_requested`` says: stop the agent and end the turn as cancelled.  ``lease_lost``
says: another process owns the turn now, so stop at once and write nothing more.

A database error while supervising is logged and tried again at the next tick.  One failed query must not stop a turn
that is running well, and if the database stays away the lease runs out and the turn is reclaimed, which is the right end.
"""

from __future__ import annotations

import asyncio
import logging
import time
from types import TracebackType

from sqlalchemy import select

from . import turns
from .journal import SessionFactory
from .models import SessionTurn

logger = logging.getLogger(__name__)

POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 10.0


class TurnSupervisor:
    """Use as ``async with``: the watching starts on entry and stops on exit."""

    def __init__(
        self,
        session_factory: SessionFactory,
        turn_id: int,
        owner: str,
        *,
        poll: float = POLL_SECONDS,
        heartbeat_every: float = HEARTBEAT_SECONDS,
        lease_seconds: float = turns.LEASE_SECONDS,
    ) -> None:
        self._session_factory = session_factory
        self._turn_id = turn_id
        self._owner = owner
        self._poll = poll
        self._heartbeat_every = heartbeat_every
        self._lease_seconds = lease_seconds
        self._task: asyncio.Task[None] | None = None
        self.cancel_requested = asyncio.Event()
        self.lease_lost = asyncio.Event()

    async def __aenter__(self) -> TurnSupervisor:
        self._task = asyncio.create_task(self._watch(), name=f"supervise-turn-{self._turn_id}")
        return self

    async def __aexit__(
        self, exc_type: type[BaseException] | None, exc: BaseException | None, traceback: TracebackType | None
    ) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _watch(self) -> None:
        last_beat = time.monotonic()  # the claim has just given the lease its full length
        while True:
            await asyncio.sleep(self._poll)
            beat = time.monotonic() - last_beat >= self._heartbeat_every
            try:
                alive = await self._tick(beat)
            except Exception:
                logger.warning("supervising turn %s failed; trying again", self._turn_id, exc_info=True)
                continue
            if beat:
                last_beat = time.monotonic()
            if not alive:
                self.lease_lost.set()
                return

    async def _tick(self, beat: bool) -> bool:
        """One look at the turn; False when the lease is no longer this worker's."""
        async with self._session_factory() as db:
            if beat:
                alive = await turns.heartbeat(db, self._turn_id, self._owner, lease_seconds=self._lease_seconds)
                await db.commit()
                if not alive:
                    return False
            if not self.cancel_requested.is_set():
                flagged = await db.scalar(select(SessionTurn.cancel_requested).where(SessionTurn.id == self._turn_id))
                if flagged:
                    self.cancel_requested.set()
        return True

    async def cancel_flagged(self) -> bool:
        """Whether a cancel was asked for, read from the turn row now rather than at the next poll.

        The permission gate reads the flag itself, so an agent can end its prompt on the strength of a cancel this
        supervisor has not seen yet; the worker asks here before it calls such a turn a success.
        """
        if self.cancel_requested.is_set():
            return True
        async with self._session_factory() as db:
            flagged = await db.scalar(select(SessionTurn.cancel_requested).where(SessionTurn.id == self._turn_id))
        if flagged:
            self.cancel_requested.set()
        return bool(flagged)
