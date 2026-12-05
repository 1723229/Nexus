"""Reclaiming the sandboxes nobody is using.

A sandbox is a candidate when its instance is running, it has been idle for longer than the threshold,
and the database holds its conversation as doing nothing: idle, paused, finished or error. The reaper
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

import httpx
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.instance import begin_stopping
from ..gateway.keys import session_key
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import InstanceState, SandboxInstance
from .engine_status import EngineStatusError, engine_status, may_be_taken
from .models import Conversation, ExecutionStatus

logger = logging.getLogger(__name__)

RECLAIMABLE = (
    ExecutionStatus.IDLE.value,
    ExecutionStatus.PAUSED.value,
    ExecutionStatus.FINISHED.value,
    ExecutionStatus.ERROR.value,
)
"""What a conversation may be doing while its sandbox is taken away; running and waiting are never."""


@dataclass(frozen=True)
class Candidate:
    """A running sandbox that looks unused, and the lease and key generations it had when it was looked at."""

    conversation_id: str
    lease_generation: int
    key_generation: int
    endpoint: str | None


@dataclass(frozen=True)
class EngineCheck:
    """What the reaper needs to ask an engine for itself: a client and the master key the session keys come from."""

    client: httpx.AsyncClient
    master_key: str


async def candidates(db: AsyncSession, *, idle_for: timedelta, limit: int = 50, now: datetime | None = None) -> list[Candidate]:
    """The running sandboxes idle for longer than ``idle_for``, the longest idle first."""
    moment = now or datetime.now(UTC)
    last_seen = func.coalesce(SandboxInstance.last_active_at, SandboxInstance.started_at, SandboxInstance.created_at)
    found = await db.execute(
        select(
            SandboxInstance.conversation_id,
            SandboxInstance.lease_generation,
            SandboxInstance.key_generation,
            SandboxInstance.endpoint,
        )
        .join(Conversation, Conversation.id == SandboxInstance.conversation_id)
        .where(
            SandboxInstance.state == InstanceState.RUNNING.value,
            last_seen < moment - idle_for,
            or_(SandboxInstance.gateway_lease_until.is_(None), SandboxInstance.gateway_lease_until <= moment),
            Conversation.execution_status.in_(RECLAIMABLE),
        )
        .order_by(last_seen)
        .limit(limit)
    )

    return [
        Candidate(str(conversation_id), int(lease), int(key_generation), None if endpoint is None else str(endpoint))
        for conversation_id, lease, key_generation, endpoint in found.all()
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


async def reclaim(db: AsyncSession, candidate: Candidate, *, driver: SandboxDriver, check: EngineCheck | None = None) -> bool:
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
        await finish_stop(db, candidate.conversation_id, candidate.key_generation + 1, driver)
    except Exception:
        await db.rollback()
        logger.exception("could not stop the idle container of conversation %s", candidate.conversation_id)
    return True


async def finish_stop(db: AsyncSession, conversation_id: str, generation: int, driver: SandboxDriver) -> bool:
    """Fence Docker's name-based stop against a concurrent retry or a newer container."""
    instance = await db.scalar(
        select(SandboxInstance)
        .where(
            SandboxInstance.conversation_id == conversation_id,
            SandboxInstance.state == InstanceState.STOPPING.value,
            SandboxInstance.key_generation == generation,
        )
        .with_for_update()
    )
    if instance is None:
        await db.commit()
        return False
    await driver.stop(conversation_id)
    instance.state = InstanceState.REMOVED.value
    instance.removed_at = datetime.now(UTC)
    await db.commit()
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
