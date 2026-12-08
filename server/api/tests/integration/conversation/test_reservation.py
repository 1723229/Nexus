"""Taking a place for a new conversation, decided on a real Postgres."""

import asyncio
import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.conversation.exceptions import (
    ConversationIdTakenError,
    SandboxLimitReachedError,
)
from src.modules.conversation.models import Conversation
from src.modules.conversation.reservation import Reservation, ReservationOutcome, reserve
from src.modules.conversation.schemas import ConversationCreate, ConversationUpdate
from src.modules.conversation.service import ConversationService
from src.modules.project.exceptions import ProjectNotFoundError
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import InstanceState, SandboxInstance
from tests.model_routing import reserve_test_conversation, seed_selection, selection_identity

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


async def test_a_project_the_caller_is_not_in_is_not_found(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await _project(db_session, test_user_2["id"], "maintainer")

    with pytest.raises(ProjectNotFoundError):
        await reserve_test_conversation(db_session, test_user["id"], _request(project_id=project), **ROOMY)


async def test_a_project_that_does_not_exist_is_not_found(db_session: AsyncSession, test_user: dict):
    with pytest.raises(ProjectNotFoundError):
        await reserve_test_conversation(db_session, test_user["id"], _request(project_id=2_000_000_000), **ROOMY)


@pytest.mark.parametrize(("limit", "callers"), [(1, 6), (3, 8), (5, 12), (8, 8), (2, 2)])
async def test_concurrent_reservations_never_pass_the_host_limit(db_session, test_db_engine, test_user, limit, callers):
    owner = test_user["id"]
    selected = await seed_selection(db_session, owner, "reservation-test-master")
    identity = selection_identity(selected)
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def attempt():
        async with sessions() as db:
            return await reserve(db, owner, _request(), max_live=limit, max_per_user=500, identity=identity)

    results = await asyncio.gather(*(attempt() for _ in range(callers)))

    created = [item for item in results if item.outcome is ReservationOutcome.CREATED]
    full = [item for item in results if item.outcome is ReservationOutcome.FULL]
    assert len(created) == min(limit, callers)
    assert len(full) == callers - len(created)
    assert all(item.conversation_id is None for item in full)
    assert len({item.conversation_id for item in created}) == len(created)
    assert await _rows(db_session, SandboxInstance) == len(created)
    assert await _rows(db_session, Conversation) == len(created)


@pytest.mark.parametrize("per_user", [1, 2, 4])
async def test_concurrent_reservations_respect_each_users_own_limit(
    db_session, test_db_engine, test_user, test_user_2, per_user
):
    first, second = test_user["id"], test_user_2["id"]
    identities = {
        first: selection_identity(await seed_selection(db_session, first, "reservation-test-master")),
        second: selection_identity(await seed_selection(db_session, second, "reservation-test-master")),
    }
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def attempt(owner: int):
        async with sessions() as db:
            return owner, await reserve(db, owner, _request(), max_live=500, max_per_user=per_user, identity=identities[owner])

    results = await asyncio.gather(*(attempt(owner) for owner in (first, second) for _ in range(per_user + 3)))

    for owner in (first, second):
        created = [item for who, item in results if who == owner and item.outcome is ReservationOutcome.CREATED]
        assert len(created) == per_user


async def test_a_full_answer_writes_nothing_and_leaves_the_session_usable(db_session, test_user):
    owner = test_user["id"]
    identity = selection_identity(await seed_selection(db_session, owner, "reservation-test-master"))
    first = await reserve(db_session, owner, _request(), max_live=1, max_per_user=1, identity=identity)
    assert first.outcome is ReservationOutcome.CREATED

    refused = await reserve(db_session, owner, _request(), max_live=1, max_per_user=1, identity=identity)

    assert refused == Reservation(ReservationOutcome.FULL)
    assert await _rows(db_session, Conversation) == 1
    again = await reserve(db_session, owner, _request(), max_live=2, max_per_user=2, identity=identity)
    assert again.outcome is ReservationOutcome.CREATED
