"""Deleting a conversation: hide it and cut its container off at once, then stop the container.

The conversation is soft-deleted and its starting or running instance moves to ``stopping`` with a new
key generation in the same transaction, so nothing reaches the engine once the request has committed.
The container is stopped afterwards; a stop that fails leaves the instance in ``stopping`` for the
reconciler to retry. The conversation's directories are not touched here: they stay for the retention
period before a worker removes them.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.access import OWNER, authorize
from ..project.models import ProjectMemberRole
from ..sandbox.driver import SandboxDriver
from ..sandbox.models import InstanceState, SandboxInstance
from .exceptions import ConversationNotFoundError, NotAllowedToDeleteError
from .models import Conversation

logger = logging.getLogger(__name__)

MAY_DELETE = {OWNER, ProjectMemberRole.MAINTAINER.value}
"""The creator, and the maintainers of the conversation's project."""


async def remove(db: AsyncSession, conversation_id: str, user_id: int, *, driver: SandboxDriver) -> None:
    """Delete the conversation and stop its container.

    Raises:
        ConversationNotFoundError: The conversation is gone, or the caller may not see it.
        NotAllowedToDeleteError: The caller may change the conversation but not delete it.
    """
    access = await authorize(db, conversation_id, user_id, lock=True)
    if access is None:
        raise ConversationNotFoundError()

    if access.role not in MAY_DELETE and not (access.owns_project_conversation and access.can_write):
        raise NotAllowedToDeleteError()

    await retire(db, conversation_id, driver=driver)


async def retire(db: AsyncSession, conversation_id: str, *, driver: SandboxDriver) -> None:
    """Retire an authorized deletion or discard a conversation that provisioning must abort."""
    now = datetime.now(UTC)
    await db.execute(
        update(Conversation).where(Conversation.id == conversation_id).values(is_deleted=True, deleted_at=now, updated_at=now)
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

    try:
        await driver.stop(conversation_id)
    except Exception:
        logger.exception("could not stop the container of the deleted conversation %s", conversation_id)
        return

    await db.execute(
        update(SandboxInstance)
        .where(SandboxInstance.conversation_id == conversation_id, SandboxInstance.state == InstanceState.STOPPING.value)
        .values(state=InstanceState.REMOVED.value, removed_at=datetime.now(UTC))
    )
    await db.commit()
