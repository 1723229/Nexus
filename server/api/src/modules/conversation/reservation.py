"""Taking a place for a new conversation: its row, its sandbox row, and a count that cannot be raced.

One transaction checks the caller's role in the project, takes a lock that every reservation
shares, counts the sandboxes that are starting, running or stopping, and only then writes the
conversation and an instance in the ``creating`` state. Two requests cannot both pass the count,
because the second waits on the lock until the first has committed. Reclaiming an idle sandbox to
make room belongs to the reaper and is not done here: a full host answers 429.
"""

import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..project.models import ProjectMemberRole
from ..project.policy import RANK, lock_projects, reachable, role_of
from ..sandbox.models import ACTIVE_STATES, InstanceState, SandboxInstance
from .exceptions import ConversationIdTakenError, ReadOnlyConversationError, SandboxLimitReachedError
from .models import Conversation
from .schemas import ConversationCreate

RESERVATION_LOCK = 7_265_001
"""The advisory lock every reservation takes, so the sandbox counts are read one at a time."""


async def _count_active(db: AsyncSession, owner_id: int | None = None) -> int:
    query = select(func.count()).select_from(SandboxInstance).where(SandboxInstance.state.in_(ACTIVE_STATES))
    if owner_id is not None:
        query = query.join(Conversation, Conversation.id == SandboxInstance.conversation_id).where(
            Conversation.owner_id == owner_id
        )

    return int((await db.execute(query)).scalar_one())


async def check_capacity(db: AsyncSession, owner_id: int, max_live: int, max_per_user: int) -> None:
    """Check both limits while the caller holds RESERVATION_LOCK."""
    if await _count_active(db) >= max_live or await _count_active(db, owner_id) >= max_per_user:
        raise SandboxLimitReachedError()


async def reserve(
    db: AsyncSession,
    user_id: int,
    payload: ConversationCreate,
    *,
    max_live: int,
    max_per_user: int,
    profile_id: int | None = None,
) -> str:
    """Write the conversation and its ``creating`` instance, and answer the conversation's id.

    Raises:
        ProjectNotFoundError: The project is gone, or private and the caller is not in it.
        ReadOnlyConversationError: The caller sees the project but may not write in it.
        ConversationIdTakenError: The id the caller chose is already a conversation.
        SandboxLimitReachedError: The host or the caller already runs as many sandboxes as allowed.
    """
    conversation_id = str(payload.conversation_id or uuid.uuid4())

    if payload.project_id is not None:
        await lock_projects(db, {payload.project_id})
        await reachable(db, payload.project_id, user_id)
        held = await role_of(db, payload.project_id, user_id, lock=True)
        if held is None or RANK[held] < RANK[ProjectMemberRole.MEMBER.value]:
            raise ReadOnlyConversationError()

    try:
        # A caller-supplied id conflict takes precedence over quota.
        await db.execute(select(func.pg_advisory_xact_lock(RESERVATION_LOCK)))
        if await db.get(Conversation, conversation_id) is not None:
            raise ConversationIdTakenError()
        await check_capacity(db, user_id, max_live, max_per_user)
    except (ConversationIdTakenError, SandboxLimitReachedError):
        await db.rollback()
        raise

    db.add(
        Conversation(
            id=conversation_id,
            owner_id=user_id,
            project_id=payload.project_id,
            tags=dict(payload.tags),
            agent_kind=payload.agent_kind,
            sandbox_profile_id=profile_id,
        )
    )
    await db.flush()
    db.add(SandboxInstance(conversation_id=conversation_id, state=InstanceState.CREATING.value, profile_id=profile_id))

    try:
        await db.commit()
    except IntegrityError as error:
        await db.rollback()
        raise ConversationIdTakenError() from error

    return conversation_id
