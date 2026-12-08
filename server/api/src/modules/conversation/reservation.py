"""Taking a place for a new conversation: its row, its sandbox row, and a count that cannot be raced.

One transaction checks the caller's role in the project, takes a lock that every reservation shares,
counts the sandboxes that are starting, running or stopping, and only then writes the conversation and
an instance in the ``creating`` state. Two requests cannot both pass the count, because the second waits
on the lock until the first has committed.

A full host is not refused straight away. ``reserve`` answers ``FULL`` and writes nothing; the caller
gives up the least recently used sandboxes the way the reaper does (``reaper.make_room``) and reserves
again. Only when nothing can be given up does the request answer 429.
"""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..project.policy import lock_projects, requiring
from ..sandbox.models import ACTIVE_STATES, InstanceState, SandboxInstance
from .exceptions import ConversationIdTakenError
from .models import Conversation
from .schemas import ConversationCreate

RESERVATION_LOCK = 7_265_001
"""The advisory lock every reservation takes, so the sandbox counts are read one at a time."""


class ReservationOutcome(StrEnum):
    """Whether a reservation produced a conversation, or found the host full."""

    CREATED = "created"
    FULL = "full"


@dataclass(frozen=True)
class Identity:
    """What the conversation records about the route it was chosen with.

    Read before the first reservation attempt: a full host rolls the transaction back, which expires
    every ORM object in the session, so the route and provider must already be plain values here.
    """

    agent_kind: str
    model: str | None
    snapshot: dict[str, object]


@dataclass(frozen=True)
class Reservation:
    """What one attempt produced; ``conversation_id`` is set exactly when the outcome is ``CREATED``."""

    outcome: ReservationOutcome
    conversation_id: str | None = None


async def count_active(db: AsyncSession, owner_id: int | None = None, *, scheduled: bool = False) -> int:
    query = select(func.count()).select_from(SandboxInstance).where(SandboxInstance.state.in_(ACTIVE_STATES))
    if owner_id is not None or scheduled:
        query = query.join(Conversation, Conversation.id == SandboxInstance.conversation_id)
    if owner_id is not None:
        query = query.where(Conversation.owner_id == owner_id)
    if scheduled:
        query = query.where(Conversation.injected["scheduled"].as_boolean().is_(True))

    return int((await db.execute(query)).scalar_one())


async def has_room(db: AsyncSession, owner_id: int, max_live: int, max_per_user: int) -> bool:
    """Whether both limits still have room; authoritative only while the caller holds RESERVATION_LOCK."""
    return await count_active(db) < max_live and await count_active(db, owner_id) < max_per_user


async def reserve(
    db: AsyncSession,
    user_id: int,
    payload: ConversationCreate,
    *,
    max_live: int,
    max_per_user: int,
    identity: Identity,
    profile_id: int | None = None,
    max_scheduled: int | None = None,
) -> Reservation:
    """Write the conversation and its ``creating`` instance, or answer that the host is full.

    Raises:
        ProjectNotFoundError: The project is gone or the caller is not a member.
        ConversationIdTakenError: The id the caller chose is already a conversation.
    """
    conversation_id = str(payload.conversation_id or uuid.uuid4())

    if payload.project_id is not None:
        await lock_projects(db, {payload.project_id})
        await requiring(db, payload.project_id, user_id, "viewer", lock_role=True)

    try:
        # A caller-supplied id conflict takes precedence over quota.
        await db.execute(select(func.pg_advisory_xact_lock(RESERVATION_LOCK)))
        if await db.get(Conversation, conversation_id) is not None:
            raise ConversationIdTakenError()
        if not await has_room(db, user_id, max_live, max_per_user) or (
            max_scheduled is not None and await count_active(db, scheduled=True) >= max_scheduled
        ):
            await db.rollback()
            return Reservation(ReservationOutcome.FULL)
    except ConversationIdTakenError:
        await db.rollback()
        raise

    db.add(
        Conversation(
            id=conversation_id,
            owner_id=user_id,
            project_id=payload.project_id,
            fallback_title=payload.fallback_title,
            tags=dict(payload.tags),
            agent_kind=identity.agent_kind,
            model=identity.model,
            execution_snapshot=identity.snapshot,
            injected={"scheduled": True} if max_scheduled is not None else {},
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

    return Reservation(ReservationOutcome.CREATED, conversation_id)
