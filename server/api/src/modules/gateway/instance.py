"""Finding the container that serves a conversation, and taking a lease on it.

Every forwarded request and every socket bumps the instance's lease generation in the same
statement that finds it. The reaper notes the generation when it picks a candidate and stops the
container only if the generation is unchanged, so a container that a request just reached is not
stopped under it. An instance that is not running, or has no address yet, is never handed out.
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.database.session import local_session
from ..sandbox.models import ACTIVE_STATES, InstanceState, SandboxInstance

logger = logging.getLogger(__name__)
HEARTBEAT_SECONDS = 15
LEASE_TTL = timedelta(seconds=3 * HEARTBEAT_SECONDS)


@dataclass(frozen=True)
class Target:
    """Where to send a request, and what to sign it with."""

    endpoint: str
    key_generation: int
    lease_generation: int


async def acquire(db: AsyncSession, conversation_id: str, *, hold: bool = False) -> Target | None:
    """Take a lease on the running instance of the conversation, or ``None`` when there is none."""
    deadline = func.now() + LEASE_TTL if hold else SandboxInstance.gateway_lease_until
    result = await db.execute(
        update(SandboxInstance)
        .where(
            SandboxInstance.conversation_id == conversation_id,
            SandboxInstance.state == InstanceState.RUNNING.value,
            SandboxInstance.endpoint.is_not(None),
        )
        .values(lease_generation=SandboxInstance.lease_generation + 1, last_active_at=func.now(), gateway_lease_until=deadline)
        .returning(SandboxInstance.endpoint, SandboxInstance.key_generation, SandboxInstance.lease_generation)
    )
    row = result.one_or_none()
    await db.commit()
    if row is None:
        return None

    endpoint, key_generation, lease_generation = row

    return Target(endpoint=str(endpoint), key_generation=int(key_generation), lease_generation=int(lease_generation))


async def renew(db: AsyncSession, conversation_id: str, key_generation: int) -> bool:
    result = await db.execute(
        update(SandboxInstance)
        .where(
            SandboxInstance.conversation_id == conversation_id,
            SandboxInstance.state == InstanceState.RUNNING.value,
            SandboxInstance.key_generation == key_generation,
        )
        .values(
            lease_generation=SandboxInstance.lease_generation + 1,
            last_active_at=func.now(),
            gateway_lease_until=func.now() + LEASE_TTL,
        )
    )
    await db.commit()
    return bool(result.rowcount)  # type: ignore[attr-defined]


@asynccontextmanager
async def hold_lease(conversation_id: str, target: Target) -> AsyncIterator[None]:
    async def heartbeat() -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            try:
                async with asyncio.timeout(HEARTBEAT_SECONDS), local_session() as db:
                    if not await renew(db, conversation_id, target.key_generation):
                        return
            except (SQLAlchemyError, TimeoutError):
                logger.warning("Sandbox lease renewal failed for conversation %s", conversation_id, exc_info=True)

    task = asyncio.create_task(heartbeat())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


async def active_state(db: AsyncSession, conversation_id: str) -> str | None:
    """The state of the conversation's one active instance, or ``None`` when it has none.

    Lets the gateway tell a container that is starting or stopping from one that does not exist.
    """
    found = await db.execute(
        select(SandboxInstance.state).where(
            SandboxInstance.conversation_id == conversation_id, SandboxInstance.state.in_(ACTIVE_STATES)
        )
    )

    return found.scalar_one_or_none()


async def begin_stopping(db: AsyncSession, conversation_id: str, lease_generation: int) -> bool:
    """Move the running instance to stopping, only if nobody took a lease since the caller looked.

    The key generation moves on in the same statement, so the session key the gateway signed with
    stops working at once. Returns whether this call made the change.
    """
    result = await db.execute(
        update(SandboxInstance)
        .where(
            SandboxInstance.conversation_id == conversation_id,
            SandboxInstance.state == InstanceState.RUNNING.value,
            SandboxInstance.lease_generation == lease_generation,
            or_(SandboxInstance.gateway_lease_until.is_(None), SandboxInstance.gateway_lease_until <= func.now()),
        )
        .values(state=InstanceState.STOPPING.value, key_generation=SandboxInstance.key_generation + 1)
    )
    await db.commit()

    return bool(result.rowcount)  # type: ignore[attr-defined]
