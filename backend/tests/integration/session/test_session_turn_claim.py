"""Creating, claiming and keeping alive a turn, on the real test-stack PostgreSQL."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from src.modules.session import turns
from src.modules.session.turns import TurnBusyError, TurnStatus

T0 = datetime(2026, 1, 1, tzinfo=UTC)
LEASE = timedelta(seconds=turns.LEASE_SECONDS)


async def queued(in_session, make_conversation):
    conversation_id = await make_conversation()
    turn, _ = await in_session(turns.create, conversation_id, "mock")
    return conversation_id, turn.id


async def test_a_new_turn_is_queued_unclaimed_and_keeps_what_it_was_made_with(in_session, stored_turn, make_conversation):
    conversation_id = await make_conversation()

    turn, created = await in_session(
        turns.create, conversation_id, "mock", input_message_id="m1", model="a", reasoning_effort="low"
    )

    row = await stored_turn(turn.id)
    assert created is True
    assert (row.status, row.attempt, row.lease_owner, row.started_at) == ("queued", 1, None, None)
    assert (row.provider, row.input_message_id, row.model, row.reasoning_effort) == ("mock", "m1", "a", "low")


async def test_a_second_turn_is_refused_while_one_is_unfinished(in_session, make_conversation):
    conversation_id, _ = await queued(in_session, make_conversation)

    with pytest.raises(TurnBusyError):
        await in_session(turns.create, conversation_id, "mock")


async def test_a_turn_for_a_conversation_that_does_not_exist_is_not_reported_as_busy(in_session):
    with pytest.raises(IntegrityError):
        await in_session(turns.create, 2_000_000_000, "mock")


async def test_the_same_idempotency_key_returns_the_turn_it_made_before(in_session, make_conversation):
    conversation_id = await make_conversation()

    first, created_first = await in_session(turns.create, conversation_id, "mock", idempotency_key="k")
    second, created_second = await in_session(turns.create, conversation_id, "mock", idempotency_key="k")

    assert (created_first, created_second) == (True, False)
    assert second.id == first.id


async def test_concurrent_creates_with_one_key_make_one_turn_and_all_get_it(in_session, make_conversation):
    conversation_id = await make_conversation()

    results = await asyncio.gather(
        *(in_session(turns.create, conversation_id, "mock", idempotency_key="race") for _ in range(8))
    )

    assert len({turn.id for turn, _ in results}) == 1
    assert sum(created for _, created in results) == 1


async def test_concurrent_creates_without_a_key_let_exactly_one_through(in_session, make_conversation):
    conversation_id = await make_conversation()

    async def attempt():
        try:
            return await in_session(turns.create, conversation_id, "mock")
        except TurnBusyError:
            return None

    results = await asyncio.gather(*(attempt() for _ in range(8)))

    assert sum(result is not None for result in results) == 1


async def test_only_one_of_many_concurrent_claimers_gets_the_turn(in_session, stored_turn, make_conversation):
    _, turn_id = await queued(in_session, make_conversation)

    claims = await asyncio.gather(*(in_session(turns.claim, turn_id, f"worker-{i}", now=T0) for i in range(6)))

    winners = [claimed for claimed in claims if claimed is not None]
    assert len(winners) == 1
    row = await stored_turn(turn_id)
    assert (row.status, row.lease_owner) == ("running", winners[0].lease_owner)
    assert row.started_at == T0
    assert row.lease_expires_at == T0 + LEASE


async def test_a_turn_that_was_claimed_cannot_be_claimed_again(in_session, make_conversation):
    _, turn_id = await queued(in_session, make_conversation)

    assert await in_session(turns.claim, turn_id, "a") is not None

    assert await in_session(turns.claim, turn_id, "b") is None


async def test_an_owner_extends_its_lease_and_nobody_else_can(in_session, stored_turn, make_conversation):
    _, turn_id = await queued(in_session, make_conversation)
    await in_session(turns.claim, turn_id, "a", now=T0)

    assert await in_session(turns.heartbeat, turn_id, "b", now=T0 + timedelta(seconds=30)) is False
    assert await in_session(turns.heartbeat, turn_id, "a", now=T0 + timedelta(seconds=30), lease_seconds=120) is True

    assert (await stored_turn(turn_id)).lease_expires_at == T0 + timedelta(seconds=150)


async def test_a_lease_that_ran_out_is_reclaimed_once_and_the_turn_fails(in_session, stored_turn, make_conversation):
    conversation_id, turn_id = await queued(in_session, make_conversation)
    await in_session(turns.claim, turn_id, "a", now=T0)

    assert (turn_id, conversation_id) not in await in_session(turns.reclaim_expired, now=T0 + timedelta(seconds=59))
    assert (turn_id, conversation_id) in await in_session(turns.reclaim_expired, now=T0 + timedelta(seconds=61))

    row = await stored_turn(turn_id)
    assert (row.status, row.error_code, row.lease_owner, row.lease_expires_at) == ("failed", "lease_expired", None, None)
    assert row.finished_at == T0 + timedelta(seconds=61)
    assert (turn_id, conversation_id) not in await in_session(turns.reclaim_expired, now=T0 + timedelta(seconds=62))


async def test_the_owner_that_lost_its_lease_learns_it_and_cannot_finish(in_session, stored_turn, make_conversation):
    _, turn_id = await queued(in_session, make_conversation)
    await in_session(turns.claim, turn_id, "a", now=T0)
    await in_session(turns.reclaim_expired, now=T0 + timedelta(seconds=61))

    assert await in_session(turns.heartbeat, turn_id, "a", now=T0 + timedelta(seconds=62)) is False
    assert await in_session(turns.finish, turn_id, "a", TurnStatus.SUCCEEDED) is False

    assert (await stored_turn(turn_id)).status == "failed"


async def test_a_reclaimed_turn_frees_the_conversation_for_a_new_one(in_session, make_conversation):
    conversation_id, turn_id = await queued(in_session, make_conversation)
    await in_session(turns.claim, turn_id, "a", now=T0)
    await in_session(turns.reclaim_expired, now=T0 + timedelta(seconds=61))

    again, created = await in_session(turns.create, conversation_id, "mock")

    assert created is True
    assert again.id != turn_id
