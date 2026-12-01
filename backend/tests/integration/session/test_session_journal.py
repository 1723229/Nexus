"""Journal behaviour on a real PostgreSQL: ordering under concurrency, idempotent retries and constraints."""

import asyncio

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from src.modules.conversation.models import Conversation
from src.modules.session.journal import JournalWriter, NewEvent, last_seq, read_events
from src.modules.session.models import ConversationEventCursor, SessionEvent


def new_event(event_id: str) -> NewEvent:
    return NewEvent(event_id=event_id, event_type="assistant_text", payload={"text": event_id})


async def stored_seqs(session_factory, conversation_id: int) -> list[int]:
    async with session_factory() as db:
        rows = await db.scalars(
            select(SessionEvent.seq).where(SessionEvent.conversation_id == conversation_id).order_by(SessionEvent.seq)
        )
        return list(rows.all())


async def test_concurrent_appends_use_every_sequence_number_exactly_once(session_factory, make_conversation):
    conversation_id = await make_conversation()
    writer = JournalWriter(session_factory)

    rows = await asyncio.gather(*(writer.append(conversation_id, new_event(f"e{index}")) for index in range(40)))

    assert sorted(row.seq for row in rows) == list(range(1, 41))
    assert await stored_seqs(session_factory, conversation_id) == list(range(1, 41))
    async with session_factory() as db:
        assert await last_seq(db, conversation_id) == 40


async def test_concurrent_retries_of_one_event_store_it_once_and_spend_no_extra_number(session_factory, make_conversation):
    conversation_id = await make_conversation()
    writer = JournalWriter(session_factory)

    rows = await asyncio.gather(*(writer.append(conversation_id, new_event("same")) for _ in range(10)))

    assert {row.seq for row in rows} == {1}
    assert await stored_seqs(session_factory, conversation_id) == [1]
    async with session_factory() as db:
        assert await last_seq(db, conversation_id) == 1
    assert (await writer.append(conversation_id, new_event("next"))).seq == 2


async def test_a_retry_after_success_returns_the_stored_event(session_factory, make_conversation):
    conversation_id = await make_conversation()
    writer = JournalWriter(session_factory)

    first = await writer.append(conversation_id, new_event("once"))
    again = await writer.append(conversation_id, new_event("once"))

    assert (again.id, again.seq) == (first.id, 1)
    async with session_factory() as db:
        assert await last_seq(db, conversation_id) == 1


async def test_each_conversation_counts_from_one(session_factory, make_conversation):
    first_id = await make_conversation()
    second_id = await make_conversation()
    writer = JournalWriter(session_factory)

    await asyncio.gather(
        *(writer.append(first_id, new_event(f"a{index}")) for index in range(5)),
        *(writer.append(second_id, new_event(f"b{index}")) for index in range(5)),
    )

    assert await stored_seqs(session_factory, first_id) == [1, 2, 3, 4, 5]
    assert await stored_seqs(session_factory, second_id) == [1, 2, 3, 4, 5]


async def test_a_sequence_number_below_one_is_rejected(session_factory, make_conversation):
    conversation_id = await make_conversation()
    async with session_factory() as db:
        db.add(SessionEvent(conversation_id=conversation_id, seq=0, event_id="zero", event_type="x", payload_json="{}"))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_a_sequence_number_cannot_be_stored_twice(session_factory, make_conversation):
    conversation_id = await make_conversation()
    await JournalWriter(session_factory).append(conversation_id, new_event("first"))
    async with session_factory() as db:
        db.add(SessionEvent(conversation_id=conversation_id, seq=1, event_id="other", event_type="x", payload_json="{}"))
        with pytest.raises(IntegrityError):
            await db.commit()


async def test_deleting_the_conversation_removes_its_events_and_cursor(session_factory, make_conversation):
    conversation_id = await make_conversation()
    writer = JournalWriter(session_factory)
    for index in range(3):
        await writer.append(conversation_id, new_event(f"e{index}"))

    async with session_factory() as db:
        await db.execute(delete(Conversation).where(Conversation.id == conversation_id))
        await db.commit()

    async with session_factory() as db:
        events = await db.scalar(
            select(func.count()).select_from(SessionEvent).where(SessionEvent.conversation_id == conversation_id)
        )
        cursors = await db.scalar(
            select(func.count())
            .select_from(ConversationEventCursor)
            .where(ConversationEventCursor.conversation_id == conversation_id)
        )
    assert (events, cursors) == (0, 0)


async def test_history_pages_run_in_sequence_order(session_factory, make_conversation):
    conversation_id = await make_conversation()
    writer = JournalWriter(session_factory)
    for index in range(10):
        await writer.append(conversation_id, new_event(f"e{index}"))

    async with session_factory() as db:
        forward = await read_events(db, conversation_id, after_seq=3, limit=4)
        newest = await read_events(db, conversation_id, limit=3)
        older = await read_events(db, conversation_id, before_seq=8, limit=3)

    assert [event.seq for event in forward] == [4, 5, 6, 7]
    assert [event.seq for event in newest] == [8, 9, 10]
    assert [event.seq for event in older] == [5, 6, 7]
