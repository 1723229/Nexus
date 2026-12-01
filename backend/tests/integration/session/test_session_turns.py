"""Turn rules on a real PostgreSQL: one unfinished turn per conversation, idempotent creation, event links."""

import asyncio

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from src.modules.session.journal import JournalWriter, NewEvent, read_events
from src.modules.session.models import SessionEvent, SessionTurn


async def add_turn(session_factory, conversation_id: int, **values) -> int:
    async with session_factory() as db:
        turn = SessionTurn(conversation_id=conversation_id, provider="mock", **values)
        db.add(turn)
        await db.commit()
        return turn.id


async def set_status(session_factory, turn_id: int, status: str) -> None:
    async with session_factory() as db:
        await db.execute(update(SessionTurn).where(SessionTurn.id == turn_id).values(status=status))
        await db.commit()


@pytest.mark.parametrize("status", ["queued", "running", "waiting_user"])
async def test_a_second_unfinished_turn_is_rejected(session_factory, make_conversation, status):
    conversation_id = await make_conversation()
    first = await add_turn(session_factory, conversation_id)
    await set_status(session_factory, first, status)

    with pytest.raises(IntegrityError):
        await add_turn(session_factory, conversation_id)


@pytest.mark.parametrize("status", ["succeeded", "failed", "cancelled"])
async def test_a_finished_turn_does_not_block_the_next_one(session_factory, make_conversation, status):
    conversation_id = await make_conversation()
    first = await add_turn(session_factory, conversation_id)
    await set_status(session_factory, first, status)

    second = await add_turn(session_factory, conversation_id)

    assert second != first


async def test_concurrent_prompts_admit_exactly_one_turn(session_factory, make_conversation):
    conversation_id = await make_conversation()

    async def attempt() -> bool:
        try:
            await add_turn(session_factory, conversation_id)
        except IntegrityError:
            return False
        return True

    results = await asyncio.gather(*(attempt() for _ in range(10)))

    assert results.count(True) == 1


async def test_an_idempotency_key_is_unique_within_a_conversation(session_factory, make_conversation):
    conversation_id = await make_conversation()
    other_conversation_id = await make_conversation()
    await add_turn(session_factory, conversation_id, idempotency_key="req-1", status="succeeded")

    with pytest.raises(IntegrityError):
        await add_turn(session_factory, conversation_id, idempotency_key="req-1", status="succeeded")

    await add_turn(session_factory, other_conversation_id, idempotency_key="req-1", status="succeeded")


async def test_turns_without_a_key_never_collide(session_factory, make_conversation):
    conversation_id = await make_conversation()
    await add_turn(session_factory, conversation_id, status="succeeded")
    await add_turn(session_factory, conversation_id, status="succeeded")


async def test_events_link_to_their_turn_and_outlive_it(session_factory, make_conversation):
    conversation_id = await make_conversation()
    turn_id = await add_turn(session_factory, conversation_id)
    writer = JournalWriter(session_factory)
    await writer.append(conversation_id, NewEvent(event_id="in-turn", event_type="turn_started", payload={}, turn_id=turn_id))
    await writer.append(conversation_id, NewEvent(event_id="no-turn", event_type="note", payload={}))

    async with session_factory() as db:
        in_turn = await read_events(db, conversation_id, turn_id=turn_id)
    assert [event.event_id for event in in_turn] == ["in-turn"]

    async with session_factory() as db:
        await db.execute(delete(SessionTurn).where(SessionTurn.id == turn_id))
        await db.commit()
    async with session_factory() as db:
        rows = await db.scalars(
            select(SessionEvent).where(SessionEvent.conversation_id == conversation_id).order_by(SessionEvent.seq)
        )
        events = list(rows.all())
    assert [event.turn_id for event in events] == [None, None]
