"""Taking a lease on a conversation's container, decided on a real Postgres."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.modules.conversation.models import Conversation
from src.modules.conversation.reaper import candidates
from src.modules.gateway.instance import Target, acquire, active_state, begin_stopping, renew
from src.modules.sandbox.models import SandboxInstance

pytestmark = pytest.mark.asyncio

CONVERSATION = "0e851eab6fe34f898d5a8a695b788bcd"
OTHER = "1f851eab6fe34f898d5a8a695b788bcd"
ENDPOINT = "http://127.0.0.1:41000"


async def accepted(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def an_instance(
    db: AsyncSession,
    owner: int,
    state: str,
    conversation: str = CONVERSATION,
    endpoint: str | None = ENDPOINT,
    key_generation: int = 0,
) -> None:
    if await db.get(Conversation, conversation) is None:
        await accepted(db, Conversation(id=conversation, owner_id=owner))

    await accepted(
        db, SandboxInstance(conversation_id=conversation, state=state, endpoint=endpoint, key_generation=key_generation)
    )


async def lease_of(db: AsyncSession, conversation: str = CONVERSATION) -> list[tuple[str, int, bool]]:
    found = await db.execute(
        select(SandboxInstance.state, SandboxInstance.lease_generation, SandboxInstance.last_active_at.is_not(None))
        .where(SandboxInstance.conversation_id == conversation)
        .order_by(SandboxInstance.id)
    )

    return [(state, lease, touched) for state, lease, touched in found.all()]


async def test_a_running_instance_is_handed_out_with_its_address_and_key_generation(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "running", key_generation=4)

    assert await acquire(db_session, CONVERSATION) == Target(endpoint=ENDPOINT, key_generation=4, lease_generation=1)


async def test_every_lease_moves_the_generation_on_and_marks_the_instance_active(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "running")
    assert await lease_of(db_session) == [("running", 0, False)]

    first = await acquire(db_session, CONVERSATION)
    second = await acquire(db_session, CONVERSATION)
    third = await acquire(db_session, CONVERSATION)

    assert [t.lease_generation for t in (first, second, third) if t is not None] == [1, 2, 3]
    assert await lease_of(db_session) == [("running", 3, True)]


@pytest.mark.parametrize("state", ["creating", "stopping", "removed", "failed"])
async def test_an_instance_that_is_not_running_is_not_handed_out_and_is_left_alone(
    db_session: AsyncSession, test_user: dict, state: str
):
    await an_instance(db_session, test_user["id"], state)

    assert await acquire(db_session, CONVERSATION) is None
    assert await lease_of(db_session) == [(state, 0, False)]


async def test_an_instance_without_an_address_is_not_handed_out(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "running", endpoint=None)

    assert await acquire(db_session, CONVERSATION) is None
    assert await lease_of(db_session) == [("running", 0, False)]


async def test_a_conversation_without_any_instance_gets_nothing(db_session: AsyncSession):
    assert await acquire(db_session, CONVERSATION) is None


async def test_an_earlier_removed_instance_does_not_hide_the_running_one(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "removed", endpoint="http://127.0.0.1:40000", key_generation=1)
    await an_instance(db_session, test_user["id"], "running", key_generation=2)

    assert await acquire(db_session, CONVERSATION) == Target(endpoint=ENDPOINT, key_generation=2, lease_generation=1)
    assert await lease_of(db_session) == [("removed", 0, False), ("running", 1, True)]


async def test_a_lease_on_one_conversation_leaves_the_others_alone(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "running")
    await an_instance(db_session, test_user["id"], "running", conversation=OTHER, endpoint="http://127.0.0.1:41001")

    await acquire(db_session, CONVERSATION)

    assert await lease_of(db_session, CONVERSATION) == [("running", 1, True)]
    assert await lease_of(db_session, OTHER) == [("running", 0, False)]


@pytest.mark.parametrize("state", ["creating", "running", "stopping"])
async def test_the_active_state_tells_a_starting_or_stopping_container_from_none(
    db_session: AsyncSession, test_user: dict, state: str
):
    await an_instance(db_session, test_user["id"], state)

    assert await active_state(db_session, CONVERSATION) == state


@pytest.mark.parametrize("state", ["removed", "failed"])
async def test_a_finished_instance_is_not_active(db_session: AsyncSession, test_user: dict, state: str):
    await an_instance(db_session, test_user["id"], state)

    assert await active_state(db_session, CONVERSATION) is None


async def test_a_conversation_without_any_instance_has_no_active_state(db_session: AsyncSession):
    assert await active_state(db_session, CONVERSATION) is None


async def key_generation_of(db: AsyncSession, conversation: str = CONVERSATION) -> list[int]:
    found = await db.execute(
        select(SandboxInstance.key_generation)
        .where(SandboxInstance.conversation_id == conversation)
        .order_by(SandboxInstance.id)
    )

    return [int(generation) for generation in found.scalars().all()]


async def test_a_stop_with_the_generation_the_reaper_saw_moves_the_instance_to_stopping(
    db_session: AsyncSession, test_user: dict
):
    await an_instance(db_session, test_user["id"], "running", key_generation=2)
    target = await acquire(db_session, CONVERSATION)
    assert target is not None

    assert await begin_stopping(db_session, CONVERSATION, target.lease_generation) is True

    assert await lease_of(db_session) == [("stopping", 1, True)]
    assert await key_generation_of(db_session) == [3]
    assert await acquire(db_session, CONVERSATION) is None


async def test_a_lease_taken_after_the_reaper_looked_stops_the_stop(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "running", key_generation=2)
    seen = await acquire(db_session, CONVERSATION)
    assert seen is not None
    await acquire(db_session, CONVERSATION)

    assert await begin_stopping(db_session, CONVERSATION, seen.lease_generation) is False

    assert await lease_of(db_session) == [("running", 2, True)]
    assert await key_generation_of(db_session) == [2]


@pytest.mark.parametrize("state", ["creating", "stopping", "removed", "failed"])
async def test_only_a_running_instance_can_begin_stopping(db_session: AsyncSession, test_user: dict, state: str):
    await an_instance(db_session, test_user["id"], state, key_generation=5)

    assert await begin_stopping(db_session, CONVERSATION, 0) is False

    assert await lease_of(db_session) == [(state, 0, False)]
    assert await key_generation_of(db_session) == [5]


async def test_a_second_stop_for_the_same_lease_changes_nothing(db_session: AsyncSession, test_user: dict):
    await an_instance(db_session, test_user["id"], "running", key_generation=0)

    assert await begin_stopping(db_session, CONVERSATION, 0) is True
    assert await begin_stopping(db_session, CONVERSATION, 0) is False
    assert await key_generation_of(db_session) == [1]


async def test_a_lease_and_a_stop_racing_on_two_sessions_never_both_win(
    db_session: AsyncSession, test_db_engine: AsyncEngine, test_user: dict
):
    sessions = async_sessionmaker(test_db_engine, class_=AsyncSession, expire_on_commit=False)

    for round_number in range(20):
        conversation = f"{round_number:032x}"
        await an_instance(db_session, test_user["id"], "running", conversation=conversation)

        async def lease(conversation: str = conversation) -> Target | None:
            async with sessions() as session:
                return await acquire(session, conversation)

        async def stop(conversation: str = conversation) -> bool:
            async with sessions() as session:
                return await begin_stopping(session, conversation, 0)

        leased, stopped = await asyncio.gather(lease(), stop())

        assert (leased is not None) != stopped, (round_number, leased, stopped)
        state, generation, _ = (await lease_of(db_session, conversation))[0]
        assert (state, generation) == (("stopping", 0) if stopped else ("running", 1))


async def test_traffic_lease_protects_idle_instances_and_expires_after_the_holder_dies(
    db_session: AsyncSession, test_user: dict
):
    await an_instance(db_session, test_user["id"], "running", key_generation=3)
    held = await acquire(db_session, CONVERSATION, hold=True)
    assert held is not None
    assert not await begin_stopping(db_session, CONVERSATION, held.lease_generation)
    assert not await renew(db_session, CONVERSATION, 2)
    assert await renew(db_session, CONVERSATION, 3)

    stale = datetime.now(UTC) - timedelta(hours=1)
    await db_session.execute(update(SandboxInstance).values(last_active_at=stale))
    await db_session.commit()
    assert not await candidates(db_session, idle_for=timedelta(minutes=10))

    await db_session.execute(update(SandboxInstance).values(gateway_lease_until=stale))
    await db_session.commit()
    [expired] = await candidates(db_session, idle_for=timedelta(minutes=10))
    assert expired.conversation_id == CONVERSATION
    assert await begin_stopping(db_session, CONVERSATION, expired.lease_generation)
    assert not await renew(db_session, CONVERSATION, 3)
