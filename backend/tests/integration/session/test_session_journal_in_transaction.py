"""Appending to the journal inside the caller's transaction, on the real test-stack PostgreSQL."""

import asyncio

from src.modules.conversation.models import Conversation
from src.modules.session.journal import JournalWriter, NewEvent, append_in, read_events


def new_event(event_id):
    return NewEvent(event_id=event_id, event_type="note", payload={"id": event_id})


async def stored(session_factory, conversation_id):
    async with session_factory() as db:
        rows = await read_events(db, conversation_id, after_seq=0, limit=100)
        return [(row.seq, row.event_id) for row in rows]


async def title_of(session_factory, conversation_id):
    async with session_factory() as db:
        conversation = await db.get(Conversation, conversation_id)
        return conversation.title


async def test_an_event_commits_together_with_the_other_writes_of_the_transaction(session_factory, make_conversation):
    conversation_id = await make_conversation()

    async with session_factory() as db:
        conversation = await db.get(Conversation, conversation_id)
        conversation.title = "ended"
        event = await append_in(db, conversation_id, new_event("a"))
        assert event.seq == 1
        await db.commit()

    assert await title_of(session_factory, conversation_id) == "ended"
    assert await stored(session_factory, conversation_id) == [(1, "a")]


async def test_an_event_is_invisible_to_others_until_the_transaction_commits(session_factory, make_conversation):
    conversation_id = await make_conversation()

    async with session_factory() as db:
        await append_in(db, conversation_id, new_event("a"))
        assert await stored(session_factory, conversation_id) == []
        await db.commit()

    assert await stored(session_factory, conversation_id) == [(1, "a")]


async def test_a_rolled_back_transaction_leaves_no_event_and_no_gap(session_factory, make_conversation):
    conversation_id = await make_conversation()

    async with session_factory() as db:
        await append_in(db, conversation_id, new_event("lost"))
        await db.rollback()

    kept = await JournalWriter(session_factory).append(conversation_id, new_event("kept"))

    assert kept.seq == 1
    assert await stored(session_factory, conversation_id) == [(1, "kept")]


async def test_an_event_id_already_stored_returns_the_stored_event_and_spends_no_number(session_factory, make_conversation):
    conversation_id = await make_conversation()
    writer = JournalWriter(session_factory)
    first = await writer.append(conversation_id, new_event("a"))

    async with session_factory() as db:
        again = await append_in(db, conversation_id, new_event("a"))
        await db.commit()

    assert again.seq == first.seq == 1
    assert (await writer.append(conversation_id, new_event("b"))).seq == 2


async def test_concurrent_transactions_appending_one_event_id_store_it_once_and_keep_their_other_writes(
    session_factory, make_conversation
):
    conversation_id = await make_conversation()

    async def append(title):
        async with session_factory() as db:
            if title:
                conversation = await db.get(Conversation, conversation_id)
                conversation.title = title
            event = await append_in(db, conversation_id, new_event("same"))
            await db.commit()
            return event.seq

    seqs = await asyncio.gather(append(None), append("b-wrote"), append(None))

    assert seqs == [1, 1, 1]
    assert await stored(session_factory, conversation_id) == [(1, "same")]
    assert await title_of(session_factory, conversation_id) == "b-wrote"
    assert (await JournalWriter(session_factory).append(conversation_id, new_event("next"))).seq == 2
