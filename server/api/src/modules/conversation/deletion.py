"""Deleting a conversation: hide it and cut its container off at once, then stop the container.

The conversation is soft-deleted and its starting or running instance moves to ``stopping`` with a new
key generation in the same transaction, so nothing reaches the engine once the request has committed.
The container is stopped afterwards; a stop that fails leaves the instance in ``stopping`` for the
reconciler to retry. The conversation's directories are not touched here: they stay for the retention
period before a worker removes them.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.access import authorize
from ..sandbox.driver import SandboxDriver
from ..sandbox.events import record
from ..sandbox.models import EventKind, InstanceState, SandboxInstance
from .exceptions import ConversationNotFoundError
from .lifecycle import finish_stop
from .models import Conversation

logger = logging.getLogger(__name__)


async def remove(db: AsyncSession, conversation_id: str, user_id: int, *, driver: SandboxDriver, scoped: bool = False) -> None:
    """Delete the conversation and stop its container.

    Raises:
        ConversationNotFoundError: The conversation is gone, or the caller may not see it.
    """
    access = await authorize(db, conversation_id, user_id, scoped=scoped, lock=True)
    if access is None:
        raise ConversationNotFoundError()

    await retire(db, conversation_id, driver=driver, actor_id=user_id)


async def retire(db: AsyncSession, conversation_id: str, *, driver: SandboxDriver, actor_id: int | None = None) -> None:
    """Retire an authorized deletion or discard a conversation that provisioning must abort."""
    now = datetime.now(UTC)
    deleted = await db.scalar(
        update(Conversation)
        .where(Conversation.id == conversation_id, Conversation.is_deleted.is_(False))
        .values(is_deleted=True, deleted_at=now, updated_at=now)
        .returning(Conversation.id)
    )
    if deleted is not None:
        record(
            db,
            EventKind.DELETED,
            actor_type="system" if actor_id is None else "user",
            actor_id=actor_id,
            conversation_id=conversation_id,
        )
    await db.execute(
        update(SandboxInstance)
        .where(
            SandboxInstance.conversation_id == conversation_id,
            SandboxInstance.state.in_((InstanceState.CREATING.value, InstanceState.RUNNING.value)),
        )
        .values(state=InstanceState.STOPPING.value, key_generation=SandboxInstance.key_generation + 1)
    )
    await db.commit()

    generation = await db.scalar(
        select(SandboxInstance.key_generation).where(
            SandboxInstance.conversation_id == conversation_id, SandboxInstance.state == InstanceState.STOPPING.value
        )
    )
    if generation is None:
        return

    try:
        await finish_stop(db, conversation_id, generation, driver)
    except Exception:
        await db.rollback()
        logger.exception("could not stop the container of the deleted conversation %s", conversation_id)
