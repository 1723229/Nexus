"""Reclaiming turns whose lease ran out, on the real test-stack PostgreSQL: failed once, with a reply and an event."""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.modules.conversation.models import Conversation, ConversationMessage
from src.modules.notification.models import Notification
from src.modules.session import turns
from src.modules.session.ending import reclaim_expired_turns
from src.modules.session.journal import read_events
from src.modules.session.turns import TurnStatus

T0 = datetime(2026, 1, 1, tzinfo=UTC)
LATE = T0 + timedelta(seconds=61)

# Other tests leave turns claimed at T0 behind in the shared database, so every check looks only at its own turns.


@pytest.fixture
def stall(session_factory, in_session, make_conversation):
    """A running turn, claimed at T0, whose worker has gone silent."""

    async def make():
        conversation_id = await make_conversation()
        message_id = "u" + uuid4().hex[:12]
        async with session_factory() as db:
            conversation = await db.get(Conversation, conversation_id)
            user_id = conversation.created_by
            db.add(
                ConversationMessage(
                    conversation_id=conversation_id,
                    sequence=1,
                    role="user",
                    content="hi",
                    created_by=user_id,
                    message_id=message_id,
                )
            )
            await db.commit()
        turn, _ = await in_session(turns.create, conversation_id, "mock", input_message_id=message_id)
        assert await in_session(turns.claim, turn.id, "a", now=T0) is not None
        return conversation_id, user_id, turn.id, message_id

    return make


def reclaimed_ids(ended):
    return [item.message.turn_id for item in ended]


async def replies(session_factory, conversation_id):
    async with session_factory() as db:
        rows = await db.scalars(
            select(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id, ConversationMessage.role == "assistant")
            .order_by(ConversationMessage.sequence)
        )
        return list(rows)


async def events(session_factory, conversation_id):
    async with session_factory() as db:
        return await read_events(db, conversation_id, after_seq=0, limit=100)


async def notice_kinds(session_factory, user_id):
    async with session_factory() as db:
        rows = await db.scalars(select(Notification.kind).where(Notification.user_id == user_id).order_by(Notification.id))
        return list(rows)


async def test_a_stalled_turn_is_failed_and_leaves_a_reply_an_event_and_a_notice(
    session_factory, in_session, stored_turn, stall
):
    conversation_id, user_id, turn_id, message_id = await stall()

    ended = await in_session(reclaim_expired_turns, now=LATE)

    assert turn_id in reclaimed_ids(ended)
    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code, turn.lease_owner, turn.finished_at) == ("failed", "lease_expired", None, LATE)
    (reply,) = await replies(session_factory, conversation_id)
    assert (reply.content, reply.error, reply.turn_id) == ("", turn.error_message, turn_id)
    assert (reply.message_id, reply.parent_message_id) == (message_id + "_", message_id)
    (event,) = await events(session_factory, conversation_id)
    assert (event.event_type, event.event_id, event.turn_id) == ("turn_finished", f"{turn_id}:turn_finished", turn_id)
    payload = json.loads(event.payload_json)
    assert (payload["status"], payload["error_code"], payload["message_id"]) == ("failed", "lease_expired", reply.message_id)
    assert await notice_kinds(session_factory, user_id) == ["turn.failed"]
    async with session_factory() as db:
        conversation = await db.get(Conversation, conversation_id)
    assert conversation.last_error_code == "lease_expired"


async def test_a_turn_whose_lease_is_still_good_is_left_alone(session_factory, in_session, stored_turn, stall):
    conversation_id, _, turn_id, _ = await stall()

    ended = await in_session(reclaim_expired_turns, now=T0 + timedelta(seconds=59))

    assert turn_id not in reclaimed_ids(ended)
    assert (await stored_turn(turn_id)).status == "running"
    assert await replies(session_factory, conversation_id) == []
    assert await events(session_factory, conversation_id) == []


async def test_a_turn_is_reclaimed_once(session_factory, in_session, stall):
    conversation_id, user_id, turn_id, _ = await stall()
    await in_session(reclaim_expired_turns, now=LATE)

    again = await in_session(reclaim_expired_turns, now=LATE + timedelta(seconds=1))

    assert turn_id not in reclaimed_ids(again)
    assert len(await replies(session_factory, conversation_id)) == 1
    assert len(await events(session_factory, conversation_id)) == 1
    assert await notice_kinds(session_factory, user_id) == ["turn.failed"]


async def test_two_reclaimers_at_once_end_a_turn_exactly_once(session_factory, in_session, stall):
    conversation_id, _, turn_id, _ = await stall()

    batches = await asyncio.gather(in_session(reclaim_expired_turns, now=LATE), in_session(reclaim_expired_turns, now=LATE))

    assert sum(turn_id in reclaimed_ids(batch) for batch in batches) == 1
    assert len(await replies(session_factory, conversation_id)) == 1
    assert len(await events(session_factory, conversation_id)) == 1


async def test_every_stalled_turn_gets_its_own_reply_in_its_own_conversation(session_factory, in_session, stall):
    first, second = await stall(), await stall()

    ended = await in_session(reclaim_expired_turns, now=LATE)

    for conversation_id, _, turn_id, _ in (first, second):
        assert turn_id in reclaimed_ids(ended)
        (reply,) = await replies(session_factory, conversation_id)
        assert reply.turn_id == turn_id
        (event,) = await events(session_factory, conversation_id)
        assert event.turn_id == turn_id


async def test_a_turn_its_worker_ended_in_time_is_not_reclaimed(session_factory, in_session, stall):
    conversation_id, _, turn_id, _ = await stall()
    assert await in_session(turns.finish, turn_id, "a", TurnStatus.SUCCEEDED, now=T0) is True

    ended = await in_session(reclaim_expired_turns, now=LATE)

    assert turn_id not in reclaimed_ids(ended)
    assert await replies(session_factory, conversation_id) == []
