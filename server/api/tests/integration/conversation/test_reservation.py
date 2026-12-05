"""Taking a place for a new conversation, decided on a real Postgres."""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.exceptions import (
    ConversationIdTakenError,
    ReadOnlyConversationError,
    SandboxLimitReachedError,
)
from src.modules.conversation.models import Conversation
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate
from src.modules.project.exceptions import ProjectNotFoundError
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import InstanceState, SandboxInstance

pytestmark = pytest.mark.asyncio

ROOMY = {"max_live": 50, "max_per_user": 50}


def _request(**fields) -> ConversationCreate:
    return ConversationCreate(tags={"acpserver": "claude-code", "pinned": "true"}, **fields)


async def _project(db: AsyncSession, owner: int, role: str | None) -> int:
    project = Project(name=f"reserve-{uuid.uuid4().hex[:8]}", created_by=owner)
    db.add(project)
    await db.commit()
    if role is not None:
        db.add(ProjectMember(project_id=project.id, user_id=owner, role=role))
        await db.commit()

    return int(project.id)


async def _rows(db: AsyncSession, model) -> int:
    return int((await db.execute(select(func.count()).select_from(model))).scalar_one())


async def test_a_reservation_writes_the_conversation_and_a_creating_instance(db_session: AsyncSession, test_user: dict):
    conversation_id = await reserve(db_session, test_user["id"], _request(), **ROOMY)

    row = await db_session.get(Conversation, conversation_id)
    instance = (
        await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == conversation_id))
    ).scalar_one()
    assert row is not None
    assert (row.owner_id, row.project_id, row.agent_kind) == (test_user["id"], None, "claude-code")
    assert row.tags == {"acpserver": "claude-code", "pinned": "true"}
    assert (instance.state, instance.key_generation, instance.endpoint) == (InstanceState.CREATING.value, 0, None)
    assert str(uuid.UUID(conversation_id)) == conversation_id


async def test_an_id_the_caller_chose_is_used_and_cannot_be_used_twice(db_session: AsyncSession, test_user: dict):
    chosen = uuid.uuid4()

    assert await reserve(db_session, test_user["id"], _request(conversation_id=chosen), **ROOMY) == str(chosen)
    with pytest.raises(ConversationIdTakenError):
        await reserve(db_session, test_user["id"], _request(conversation_id=chosen), **ROOMY)

    assert await _rows(db_session, Conversation) == 1
    assert await _rows(db_session, SandboxInstance) == 1


async def test_the_hosts_limit_refuses_and_writes_nothing(db_session: AsyncSession, test_user: dict):
    await reserve(db_session, test_user["id"], _request(), max_live=2, max_per_user=50)
    await reserve(db_session, test_user["id"], _request(), max_live=2, max_per_user=50)

    with pytest.raises(SandboxLimitReachedError):
        await reserve(db_session, test_user["id"], _request(), max_live=2, max_per_user=50)

    assert await _rows(db_session, Conversation) == 2
    assert await _rows(db_session, SandboxInstance) == 2


async def test_the_callers_own_limit_refuses_and_writes_nothing(db_session: AsyncSession, test_user: dict):
    await reserve(db_session, test_user["id"], _request(), max_live=50, max_per_user=1)

    with pytest.raises(SandboxLimitReachedError):
        await reserve(db_session, test_user["id"], _request(), max_live=50, max_per_user=1)

    assert await _rows(db_session, Conversation) == 1


async def test_a_stopped_or_failed_instance_no_longer_counts(db_session: AsyncSession, test_user: dict):
    first = await reserve(db_session, test_user["id"], _request(), max_live=1, max_per_user=1)
    instance = (await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == first))).scalar_one()
    instance.state = InstanceState.REMOVED.value
    await db_session.commit()

    second = await reserve(db_session, test_user["id"], _request(), max_live=1, max_per_user=1)

    assert second != first


async def test_every_active_state_counts_against_the_limit(db_session: AsyncSession, test_user: dict):
    for state in (InstanceState.CREATING, InstanceState.RUNNING, InstanceState.STOPPING):
        identifier = await reserve(db_session, test_user["id"], _request(), **ROOMY)
        instance = (
            await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == identifier))
        ).scalar_one()
        instance.state = state.value
        await db_session.commit()

    with pytest.raises(SandboxLimitReachedError):
        await reserve(db_session, test_user["id"], _request(), max_live=3, max_per_user=50)


async def test_a_member_may_start_a_conversation_in_the_project(db_session: AsyncSession, test_user: dict):
    project = await _project(db_session, test_user["id"], "member")

    identifier = await reserve(db_session, test_user["id"], _request(project_id=project), **ROOMY)

    assert (await db_session.get(Conversation, identifier)).project_id == project  # type: ignore[union-attr]


async def test_a_viewer_may_not_start_a_conversation_in_the_project(db_session: AsyncSession, test_user: dict):
    project = await _project(db_session, test_user["id"], "viewer")

    with pytest.raises(ReadOnlyConversationError):
        await reserve(db_session, test_user["id"], _request(project_id=project), **ROOMY)

    assert await _rows(db_session, Conversation) == 0


async def test_a_private_project_the_caller_is_not_in_is_not_found(db_session: AsyncSession, test_user: dict):
    project = await _project(db_session, test_user["id"], None)

    with pytest.raises(ProjectNotFoundError):
        await reserve(db_session, test_user["id"], _request(project_id=project), **ROOMY)


async def test_a_project_that_does_not_exist_is_not_found(db_session: AsyncSession, test_user: dict):
    with pytest.raises(ProjectNotFoundError):
        await reserve(db_session, test_user["id"], _request(project_id=2_000_000_000), **ROOMY)
