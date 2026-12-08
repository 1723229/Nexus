"""The one way a sandbox leaves ``stopping``: its container is stopped and the instance becomes removed.

Whoever moved the instance to ``stopping`` (a deletion, the reaper, a make-room pass) has already moved
the key generation on, so nothing reaches the engine any more. What is left is the same for all of them
and for the reconciler that retries a stop that failed, so it lives here once.
"""

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..sandbox.driver import SandboxDriver
from ..sandbox.events import record
from ..sandbox.models import EventKind, InstanceState, SandboxInstance


async def finish_stop(
    db: AsyncSession,
    conversation_id: str,
    generation: int,
    driver: SandboxDriver,
    *,
    event: EventKind | None = None,
    actor_type: Literal["system", "admin", "user"] = "system",
    actor_id: int | None = None,
) -> bool:
    """Stop the container of a stopping instance and mark it removed; ``False`` when it was not the one asked for.

    Docker's stop is by name, so the instance is locked and matched on ``generation``: a concurrent retry or
    a newer container of the same conversation is never stopped by an older caller.
    """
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
    if event is not None:
        record(
            db,
            event,
            actor_type=actor_type,
            actor_id=actor_id,
            conversation_id=conversation_id,
            instance_id=instance.id,
            had_container=True,
        )
    await db.commit()
    return True
