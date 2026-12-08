"""Reclaiming the sandboxes nobody is using.

A sandbox is a candidate when its instance is running, it has been idle for longer than the threshold,
and the database holds its conversation as doing nothing: idle, paused, finished, error or stuck. The reaper
notes the lease generation when it picks a candidate. Given an ``EngineCheck`` it then asks the engine
itself, because the database status can lag, and stops only when the engine reports the conversation
quiet too. It stops the container only if no request has taken a lease since the pick, which is what
``begin_stopping`` checks in one statement. From there the stop is the one a deletion does: the key
generation has already moved on, the container is stopped, and the instance becomes removed; a stop
that fails leaves it stopping for the reconciler to retry.

An engine that cannot be reached, does not know the conversation or answers unreadably is left alone.

The gateway renews a short lease while a socket or request is open.
"""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import ColumnElement, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.instance import begin_stopping
from ..gateway.keys import session_key
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import EventKind, InstanceState, SandboxInstance
from .engine_status import EngineStatusError, engine_status, may_be_taken
from .lifecycle import finish_stop
from .models import Conversation, ExecutionStatus
from .reservation import count_active, has_room

logger = logging.getLogger(__name__)

RECLAIMABLE = (
    ExecutionStatus.IDLE.value,
    ExecutionStatus.PAUSED.value,
    ExecutionStatus.FINISHED.value,
    ExecutionStatus.ERROR.value,
    ExecutionStatus.STUCK.value,
)
"""What a conversation may be doing while its sandbox is taken away; running and waiting are never."""


@dataclass(frozen=True)
class Candidate:
    """A running sandbox that looks unused, and the lease and key generations it had when it was looked at."""

    conversation_id: str
    lease_generation: int
    key_generation: int
    endpoint: str | None
    owner_id: int


@dataclass(frozen=True)
class EngineCheck:
    """What the reaper needs to ask an engine for itself: a client and the master key the session keys come from."""

    client: httpx.AsyncClient
    master_key: str


async def candidates(
    db: AsyncSession,
    *,
    idle_for: timedelta | None,
    limit: int = 50,
    now: datetime | None = None,
    owner_first: int | None = None,
) -> list[Candidate]:
    """The running sandboxes nobody holds, the longest idle first.

    ``idle_for`` bounds how recent a use keeps a sandbox safe; ``None`` means quota pressure takes the
    least recently used sandbox however recently it was used. ``owner_first`` puts one user's sandboxes
    ahead of everyone else's, so a full host gives up the caller's own work before somebody else's.
    """
    moment = now or datetime.now(UTC)
    last_seen = func.coalesce(SandboxInstance.last_active_at, SandboxInstance.started_at, SandboxInstance.created_at)
    conditions = [
        SandboxInstance.state == InstanceState.RUNNING.value,
        or_(SandboxInstance.gateway_lease_until.is_(None), SandboxInstance.gateway_lease_until <= moment),
        Conversation.execution_status.in_(RECLAIMABLE),
    ]
    if idle_for is not None:
        conditions.append(last_seen < moment - idle_for)

    ordering: list[ColumnElement[Any]] = [last_seen]
    if owner_first is not None:
        ordering.insert(0, case((Conversation.owner_id == owner_first, 0), else_=1))

    found = await db.execute(
        select(
            SandboxInstance.conversation_id,
            SandboxInstance.lease_generation,
            SandboxInstance.key_generation,
            SandboxInstance.endpoint,
            Conversation.owner_id,
        )
        .join(Conversation, Conversation.id == SandboxInstance.conversation_id)
        .where(*conditions)
        .order_by(*ordering, SandboxInstance.id)
        .limit(limit)
    )

    return [
        Candidate(conversation_id, lease, key_generation, endpoint, owner_id)
        for conversation_id, lease, key_generation, endpoint, owner_id in found.all()
    ]


async def _engine_agrees(check: EngineCheck, candidate: Candidate) -> bool:
    """Whether the engine itself reports the conversation as doing nothing."""
    if candidate.endpoint is None:
        return False

    key = session_key(check.master_key, candidate.conversation_id, candidate.key_generation)
    try:
        status = await engine_status(check.client, candidate.endpoint, key, candidate.conversation_id)
    except EngineStatusError as error:
        logger.warning("could not ask the engine of conversation %s: %s", candidate.conversation_id, error)
        return False

    return may_be_taken(status)


async def reclaim(
    db: AsyncSession,
    candidate: Candidate,
    *,
    driver: SandboxDriver,
    check: EngineCheck | None = None,
    reason: EventKind = EventKind.RECLAIMED_IDLE,
) -> bool:
    """Stop the candidate's container unless the engine says it is busy or a request reached it since it was picked.

    Returns whether this call took the sandbox: ``False`` means the engine did not agree or somebody leased
    it first, and nothing was touched. ``True`` with a failed stop leaves the instance stopping, for the
    reconciler. Without ``check`` the status the database holds is trusted.
    """
    if check is not None and not await _engine_agrees(check, candidate):
        return False

    if not await begin_stopping(db, candidate.conversation_id, candidate.lease_generation):
        return False

    try:
        await finish_stop(db, candidate.conversation_id, candidate.key_generation + 1, driver, event=reason)
    except Exception:
        await db.rollback()
        logger.exception("could not stop the idle container of conversation %s", candidate.conversation_id)

    return True


async def reclaim_idle(
    db: AsyncSession,
    *,
    driver: SandboxDriver,
    idle_for: timedelta,
    limit: int = 50,
    now: datetime | None = None,
    check: EngineCheck | None = None,
) -> int:
    """Reclaim every candidate that is still unused when its turn comes; how many were taken."""
    picked = await candidates(db, idle_for=idle_for, limit=limit, now=now)
    # End the read transaction: asking the engines below can take seconds each.
    await db.commit()

    taken = 0
    for candidate in picked:
        if await reclaim(db, candidate, driver=driver, check=check):
            taken += 1

    return taken


async def make_room(
    db: AsyncSession,
    *,
    user_id: int,
    max_live: int,
    max_per_user: int,
    driver: SandboxDriver,
    limit: int = 10,
    now: datetime | None = None,
    check: EngineCheck | None = None,
) -> bool:
    """Check both quotas between stops, including when a new limit is below current usage."""
    if max_live <= 0 or max_per_user <= 0:
        return False
    picked = await candidates(db, idle_for=None, limit=limit, now=now, owner_first=user_id)
    for candidate in picked:
        own_limit_reached = await count_active(db, user_id) >= max_per_user
        room = not own_limit_reached and await count_active(db) < max_live
        await db.commit()
        if room:
            return True
        if own_limit_reached and candidate.owner_id != user_id:
            continue
        await reclaim(db, candidate, driver=driver, check=check, reason=EventKind.RECLAIMED_QUOTA)

    room = await has_room(db, user_id, max_live, max_per_user)
    await db.commit()
    return room
