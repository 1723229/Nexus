"""TurnSupervisor on the real test-stack PostgreSQL: it keeps the lease and reports a cancel request or a lost lease."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest

from src.modules.session import turns
from src.modules.session.supervisor import TurnSupervisor

FAST = {"poll": 0.05, "heartbeat_every": 0.1}
WAIT = 10.0


async def claimed(in_session, make_conversation, lease_seconds=1.0) -> int:
    conversation_id = await make_conversation()
    turn, _ = await in_session(turns.create, conversation_id, "mock")
    assert await in_session(turns.claim, turn.id, "a", lease_seconds=lease_seconds) is not None
    return turn.id


async def test_the_lease_is_extended_while_the_turn_runs(session_factory, in_session, stored_turn, make_conversation):
    turn_id = await claimed(in_session, make_conversation)
    first = (await stored_turn(turn_id)).lease_expires_at

    async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST):
        await asyncio.sleep(0.6)

    assert (await stored_turn(turn_id)).lease_expires_at - first > timedelta(seconds=20)


async def test_the_lease_is_left_alone_between_heartbeats(session_factory, in_session, stored_turn, make_conversation):
    turn_id = await claimed(in_session, make_conversation)
    first = (await stored_turn(turn_id)).lease_expires_at

    async with TurnSupervisor(session_factory, turn_id, "a", poll=0.05, heartbeat_every=60, lease_seconds=30):
        await asyncio.sleep(0.4)

    assert (await stored_turn(turn_id)).lease_expires_at == first


async def test_a_turn_waiting_for_the_user_keeps_its_lease_too(session_factory, in_session, stored_turn, make_conversation):
    turn_id = await claimed(in_session, make_conversation)
    first = (await stored_turn(turn_id)).lease_expires_at
    assert await in_session(turns.set_waiting, turn_id, "a", True) is True

    async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST):
        await asyncio.sleep(0.6)

    row = await stored_turn(turn_id)
    assert row.status == "waiting_user"
    assert row.lease_expires_at - first > timedelta(seconds=20)


async def test_a_cancel_request_made_while_supervising_is_reported(session_factory, in_session, make_conversation):
    turn_id = await claimed(in_session, make_conversation)

    async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST) as supervisor:
        assert not supervisor.cancel_requested.is_set()
        await in_session(turns.request_cancel, turn_id)
        await asyncio.wait_for(supervisor.cancel_requested.wait(), WAIT)

        assert not supervisor.lease_lost.is_set()


async def test_a_cancel_request_made_before_supervising_began_is_reported_too(session_factory, in_session, make_conversation):
    turn_id = await claimed(in_session, make_conversation)
    await in_session(turns.request_cancel, turn_id)

    async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST) as supervisor:
        await asyncio.wait_for(supervisor.cancel_requested.wait(), WAIT)


async def test_a_lease_that_was_taken_away_is_reported_and_not_given_back(
    session_factory, in_session, stored_turn, make_conversation
):
    turn_id = await claimed(in_session, make_conversation)
    reclaimed = await in_session(turns.reclaim_expired, now=datetime.now(UTC) + timedelta(hours=1))
    assert turn_id in [reclaimed_id for reclaimed_id, _ in reclaimed]

    async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST) as supervisor:
        await asyncio.wait_for(supervisor.lease_lost.wait(), WAIT)

        assert not supervisor.cancel_requested.is_set()

    row = await stored_turn(turn_id)
    assert (row.status, row.error_code, row.lease_owner, row.lease_expires_at) == ("failed", "lease_expired", None, None)


async def test_leaving_the_block_stops_the_watching(session_factory, in_session, stored_turn, make_conversation):
    turn_id = await claimed(in_session, make_conversation)
    async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST):
        await asyncio.sleep(0.3)
    settled = (await stored_turn(turn_id)).lease_expires_at

    await asyncio.sleep(0.4)

    assert (await stored_turn(turn_id)).lease_expires_at == settled


async def test_an_error_in_the_block_comes_through_and_the_watching_still_stops(
    session_factory, in_session, stored_turn, make_conversation
):
    turn_id = await claimed(in_session, make_conversation)

    with pytest.raises(RuntimeError, match="the agent broke"):
        async with TurnSupervisor(session_factory, turn_id, "a", lease_seconds=30, **FAST):
            await asyncio.sleep(0.2)
            raise RuntimeError("the agent broke")

    settled = (await stored_turn(turn_id)).lease_expires_at
    await asyncio.sleep(0.3)
    assert (await stored_turn(turn_id)).lease_expires_at == settled


async def test_a_block_left_at_once_is_harmless(session_factory, in_session, make_conversation):
    turn_id = await claimed(in_session, make_conversation)

    async with TurnSupervisor(session_factory, turn_id, "a", **FAST):
        pass
