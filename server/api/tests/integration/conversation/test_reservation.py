"""Taking a place for a new conversation, decided on a real Postgres."""

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.exceptions import (
    ConversationIdTakenError,
    SandboxLimitReachedError,
)
from src.modules.conversation.models import Conversation
from src.modules.conversation.schemas import ConversationCreate, ConversationUpdate
from src.modules.conversation.service import ConversationService
from src.modules.project.exceptions import ProjectMembersOnlyError, ProjectNotFoundError
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import InstanceState, SandboxInstance
from tests.model_routing import reserve_test_conversation

pytestmark = pytest.mark.asyncio

ROOMY = {"max_live": 50, "max_per_user": 50}


def _request(**fields) -> ConversationCreate:
    return ConversationCreate(tags={"pinned": "true"}, **fields)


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
    conversation_id = await reserve_test_conversation(db_session, test_user["id"], _request(), **ROOMY)

    row = await db_session.get(Conversation, conversation_id)
    instance = (
        await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == conversation_id))
    ).scalar_one()
    assert row is not None
    assert (row.owner_id, row.project_id, row.agent_kind) == (test_user["id"], None, "claude-code")
    assert row.tags == {"pinned": "true"}
    assert (instance.state, instance.key_generation, instance.endpoint) == (InstanceState.CREATING.value, 0, None)
    assert str(uuid.UUID(conversation_id)) == conversation_id


async def test_an_id_the_caller_chose_is_used_and_cannot_be_used_twice(db_session: AsyncSession, test_user: dict):
    chosen = uuid.uuid4()

    assert await reserve_test_conversation(db_session, test_user["id"], _request(conversation_id=chosen), **ROOMY) == str(
        chosen
    )
    with pytest.raises(ConversationIdTakenError):
        await reserve_test_conversation(db_session, test_user["id"], _request(conversation_id=chosen), **ROOMY)

    assert await _rows(db_session, Conversation) == 1
    assert await _rows(db_session, SandboxInstance) == 1


async def test_the_hosts_limit_refuses_and_writes_nothing(db_session: AsyncSession, test_user: dict):
    await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=2, max_per_user=50)
    await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=2, max_per_user=50)

    with pytest.raises(SandboxLimitReachedError):
        await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=2, max_per_user=50)

    assert await _rows(db_session, Conversation) == 2
    assert await _rows(db_session, SandboxInstance) == 2


async def test_the_callers_own_limit_refuses_and_writes_nothing(db_session: AsyncSession, test_user: dict):
    await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=50, max_per_user=1)

    with pytest.raises(SandboxLimitReachedError):
        await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=50, max_per_user=1)

    assert await _rows(db_session, Conversation) == 1


async def test_a_stopped_or_failed_instance_no_longer_counts(db_session: AsyncSession, test_user: dict):
    first = await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=1, max_per_user=1)
    instance = (await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == first))).scalar_one()
    instance.state = InstanceState.REMOVED.value
    await db_session.commit()

    second = await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=1, max_per_user=1)

    assert second != first


async def test_every_active_state_counts_against_the_limit(db_session: AsyncSession, test_user: dict):
    for state in (InstanceState.CREATING, InstanceState.RUNNING, InstanceState.STOPPING):
        identifier = await reserve_test_conversation(db_session, test_user["id"], _request(), **ROOMY)
        instance = (
            await db_session.execute(select(SandboxInstance).where(SandboxInstance.conversation_id == identifier))
        ).scalar_one()
        instance.state = state.value
        await db_session.commit()

    with pytest.raises(SandboxLimitReachedError):
        await reserve_test_conversation(db_session, test_user["id"], _request(), max_live=3, max_per_user=50)


async def test_a_member_may_start_a_conversation_in_the_project(db_session: AsyncSession, test_user: dict):
    project = await _project(db_session, test_user["id"], "member")

    identifier = await reserve_test_conversation(db_session, test_user["id"], _request(project_id=project), **ROOMY)

    assert (await db_session.get(Conversation, identifier)).project_id == project  # type: ignore[union-attr]


async def test_a_viewer_can_create_filter_and_assign_only_their_own_chat(db_session, test_user, test_user_2):
    owner, colleague = test_user["id"], test_user_2["id"]
    project = await _project(db_session, owner, "viewer")
    db_session.add(ProjectMember(project_id=project, user_id=colleague, role="maintainer"))
    await db_session.commit()
    cid = await reserve_test_conversation(db_session, owner, _request(project_id=project), **ROOMY)
    service = ConversationService()
    assert [item.id for item in (await service.list_page(owner, db_session, project_id=project)).items] == [cid]
    assert (await service.list_page(colleague, db_session, project_id=project)).items == []
    await service.update(cid, owner, ConversationUpdate(project_id=None), db_session)
    assert (await service.update(cid, owner, ConversationUpdate(project_id=project), db_session)).project_id == project
    assert await service.batch_get([uuid.UUID(cid)], colleague, db_session) == [None]


async def test_listed_project_requires_membership_to_classify_a_chat(db_session, test_user, test_user_2):
    project = Project(name="listed", created_by=test_user_2["id"], visibility="listed")
    db_session.add(project)
    await db_session.commit()
    with pytest.raises(ProjectMembersOnlyError):
        await reserve_test_conversation(db_session, test_user["id"], _request(project_id=project.id), **ROOMY)


async def test_a_private_project_the_caller_is_not_in_is_not_found(db_session: AsyncSession, test_user: dict):
    project = await _project(db_session, test_user["id"], None)

    with pytest.raises(ProjectNotFoundError):
        await reserve_test_conversation(db_session, test_user["id"], _request(project_id=project), **ROOMY)


async def test_a_project_that_does_not_exist_is_not_found(db_session: AsyncSession, test_user: dict):
    with pytest.raises(ProjectNotFoundError):
        await reserve_test_conversation(db_session, test_user["id"], _request(project_id=2_000_000_000), **ROOMY)
