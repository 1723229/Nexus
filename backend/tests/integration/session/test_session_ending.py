"""Ending a turn on the real test-stack PostgreSQL: reply, state, closing event and notice are stored together."""

import json
from datetime import UTC, datetime, timedelta
from typing import NamedTuple
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.modules.conversation.models import Conversation, ConversationMessage
from src.modules.notification.models import Notification
from src.modules.session import turns
from src.modules.session.ending import end_turn
from src.modules.session.journal import read_events
from src.modules.session.models import SessionTurn
from src.modules.session.turns import TurnStatus

T0 = datetime(2026, 1, 1, tzinfo=UTC)


class Started(NamedTuple):
    conversation_id: int
    user_id: int
    turn_id: int
    message_id: str


@pytest.fixture
def start(session_factory, in_session, make_conversation):
    async def make() -> Started:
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
                    artifacts_mode="default",
                )
            )
            await db.commit()
        turn, _ = await in_session(turns.create, conversation_id, "mock", input_message_id=message_id, model="m-1")
        await in_session(turns.claim, turn.id, "a", now=T0)
        return Started(conversation_id, user_id, turn.id, message_id)

    return make


async def end(session_factory, turn_id, status, owner="a", **values):
    async with session_factory() as db:
        turn = await db.get(SessionTurn, turn_id)
        ended = await end_turn(db, turn, owner, status, now=T0, **values)
        await db.commit()
        return ended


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


async def notices(session_factory, user_id):
    async with session_factory() as db:
        rows = await db.scalars(select(Notification).where(Notification.user_id == user_id).order_by(Notification.id))
        return [(row.kind, row.body) for row in rows]


async def conversation_row(session_factory, conversation_id):
    async with session_factory() as db:
        return await db.get(Conversation, conversation_id)


async def test_a_succeeded_turn_stores_its_reply_state_event_and_notice_together(session_factory, start, stored_turn):
    started = await start()

    ended = await end(session_factory, started.turn_id, TurnStatus.SUCCEEDED, text="All done.", stop_reason="end_turn")

    (reply,) = await replies(session_factory, started.conversation_id)
    assert (reply.sequence, reply.message_id, reply.parent_message_id) == (2, started.message_id + "_", started.message_id)
    assert (reply.content, reply.error, reply.turn_id) == ("All done.", None, started.turn_id)
    assert json.loads(reply.content_json) == [{"type": "text", "text": "All done."}]
    assert (reply.endpoint, reply.model, reply.artifacts_mode) == ("mock", "m-1", "default")
    assert (reply.sender, reply.is_created_by_user, reply.is_final) == ("assistant", False, True)
    turn = await stored_turn(started.turn_id)
    assert (turn.status, turn.stop_reason, turn.finished_at, turn.lease_owner) == ("succeeded", "end_turn", T0, None)
    (event,) = await events(session_factory, started.conversation_id)
    assert (event.seq, event.event_type, event.turn_id) == (1, "turn_finished", started.turn_id)
    assert event.event_id == f"{started.turn_id}:turn_finished"
    assert json.loads(event.payload_json) == {
        "status": "succeeded",
        "error_code": None,
        "error_message": None,
        "stop_reason": "end_turn",
        "message_id": reply.message_id,
        "attempt": 1,
    }
    assert [kind for kind, _ in await notices(session_factory, started.user_id)] == ["turn.succeeded"]
    assert (ended.message.message_id, ended.event.seq) == (reply.message_id, 1)


async def test_a_failed_turn_keeps_the_text_so_far_and_says_why(session_factory, start, stored_turn):
    started = await start()

    await end(
        session_factory,
        started.turn_id,
        TurnStatus.FAILED,
        text="Partial",
        error_code="acp_prompt_error",
        error_message="the agent broke",
    )

    (reply,) = await replies(session_factory, started.conversation_id)
    assert (reply.content, reply.error) == ("Partial", "the agent broke")
    turn = await stored_turn(started.turn_id)
    assert (turn.status, turn.error_code, turn.error_message) == ("failed", "acp_prompt_error", "the agent broke")
    (event,) = await events(session_factory, started.conversation_id)
    assert json.loads(event.payload_json)["error_code"] == "acp_prompt_error"
    (kind, body) = (await notices(session_factory, started.user_id))[0]
    assert kind == "turn.failed"
    assert "the agent broke" in body
    conversation = await conversation_row(session_factory, started.conversation_id)
    assert conversation.last_error_code == "acp_prompt_error"


async def test_a_turn_that_produced_nothing_still_leaves_an_empty_reply_that_carries_the_error(session_factory, start):
    started = await start()

    await end(session_factory, started.turn_id, TurnStatus.FAILED, error_code="x", error_message="no output")

    (reply,) = await replies(session_factory, started.conversation_id)
    assert (reply.content, reply.content_json, reply.error) == ("", "[]", "no output")


async def test_a_cancelled_turn_keeps_its_text_and_leaves_the_last_error_of_the_conversation_alone(
    session_factory, start, stored_turn
):
    started = await start()
    async with session_factory() as db:
        conversation = await db.get(Conversation, started.conversation_id)
        conversation.last_error_code = "earlier"
        await db.commit()

    await end(session_factory, started.turn_id, TurnStatus.CANCELLED, text="Working", error_code="cancelled")

    (reply,) = await replies(session_factory, started.conversation_id)
    assert (reply.content, reply.error) == ("Working", None)
    assert (await stored_turn(started.turn_id)).status == "cancelled"
    assert (await conversation_row(session_factory, started.conversation_id)).last_error_code == "earlier"


async def test_the_last_error_follows_failures_and_a_retry_gets_a_reply_of_its_own(session_factory, in_session, start):
    started = await start()
    await end(session_factory, started.turn_id, TurnStatus.FAILED, text="half", error_code="boom", error_message="broke")
    assert (await conversation_row(session_factory, started.conversation_id)).last_error_message == "broke"
    retry, _ = await in_session(turns.retry, started.turn_id)
    await in_session(turns.claim, retry.id, "b", now=T0)

    await end(session_factory, retry.id, TurnStatus.SUCCEEDED, owner="b", text="fine")

    conversation = await conversation_row(session_factory, started.conversation_id)
    assert (conversation.last_error_code, conversation.last_error_message) == (None, None)
    first, second = await replies(session_factory, started.conversation_id)
    assert first.message_id == started.message_id + "_"
    assert second.message_id != first.message_id
    assert (second.parent_message_id, second.content, second.turn_id) == (started.message_id, "fine", retry.id)
    assert second.sequence == first.sequence + 1


async def test_a_worker_that_lost_its_lease_ends_nothing_and_writes_nothing(session_factory, in_session, start, stored_turn):
    started = await start()
    await in_session(turns.reclaim_expired, now=T0 + timedelta(seconds=61))

    assert await end(session_factory, started.turn_id, TurnStatus.SUCCEEDED, text="late") is None

    assert await replies(session_factory, started.conversation_id) == []
    assert await events(session_factory, started.conversation_id) == []
    assert await notices(session_factory, started.user_id) == []
    assert (await stored_turn(started.turn_id)).error_code == "lease_expired"


async def test_a_transaction_that_rolls_back_leaves_the_turn_as_it_was_and_the_ending_can_be_redone(
    session_factory, start, stored_turn
):
    started = await start()
    async with session_factory() as db:
        turn = await db.get(SessionTurn, started.turn_id)
        assert await end_turn(db, turn, "a", TurnStatus.SUCCEEDED, text="x", now=T0) is not None
        await db.rollback()

    assert (await stored_turn(started.turn_id)).status == "running"
    assert await replies(session_factory, started.conversation_id) == []
    assert await events(session_factory, started.conversation_id) == []
    assert await notices(session_factory, started.user_id) == []
    ended = await end(session_factory, started.turn_id, TurnStatus.SUCCEEDED, text="x")
    assert ended.event.seq == 1
