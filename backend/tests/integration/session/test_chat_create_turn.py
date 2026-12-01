"""Queueing a prompt through the chat entry point, on the real test-stack PostgreSQL.

The message and its turn are committed together, a busy conversation keeps no stray message, and a replayed client id
neither stores nor dispatches anything twice.  The dispatcher is a parameter of ``create_turn``, so these tests record
the hand-over without starting an agent.
"""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import func, select

from src.interfaces.api.chat.common import create_turn
from src.modules.common.exceptions import ResourceExistsError, ValidationError
from src.modules.conversation.models import Conversation, ConversationMessage
from src.modules.project.models import ProjectMember
from src.modules.project.policy import ProjectRole
from src.modules.session.models import SessionTurn
from src.modules.session.turns import TurnBusyError


class Dispatched:
    def __init__(self):
        self.ids = []

    async def __call__(self, turn_id):
        self.ids.append(turn_id)


@pytest_asyncio.fixture
async def chat(session_factory, make_conversation):
    """A conversation whose creator is a member of its project, with the principal that acts as that creator."""
    conversation_id = await make_conversation()
    async with session_factory() as db:
        conversation = await db.get(Conversation, conversation_id)
        db.add(ProjectMember(project_id=conversation.project_id, user_id=conversation.created_by, role=ProjectRole.OWNER.value))
        await db.commit()
        return conversation_id, SimpleNamespace(user_id=conversation.created_by)


async def send(session_factory, principal, conversation_id, dispatch, **body):
    async with session_factory() as db:
        payload = {"conversationId": str(conversation_id), "text": "hello", **body}
        return await create_turn(payload, principal, db, dispatch=dispatch)


async def user_messages(session_factory, conversation_id):
    async with session_factory() as db:
        return await db.scalar(
            select(func.count())
            .select_from(ConversationMessage)
            .where(ConversationMessage.conversation_id == conversation_id, ConversationMessage.role == "user")
        )


async def test_a_prompt_stores_its_message_and_a_queued_turn_and_hands_the_turn_over_once(session_factory, chat):
    conversation_id, principal = chat
    dispatched = Dispatched()

    message, turn = await send(session_factory, principal, conversation_id, dispatched)

    assert message.content == "hello"
    assert (turn.status, turn.input_message_id) == ("queued", message.message_id)
    assert dispatched.ids == [turn.id]
    async with session_factory() as db:
        assert (await db.get(SessionTurn, turn.id)).conversation_id == conversation_id
    assert await user_messages(session_factory, conversation_id) == 1


async def test_a_replayed_client_id_returns_the_same_message_and_turn_and_dispatches_nothing(session_factory, chat):
    conversation_id, principal = chat
    dispatched = Dispatched()
    first_message, first_turn = await send(session_factory, principal, conversation_id, dispatched, clientId="k1")

    message, turn = await send(session_factory, principal, conversation_id, dispatched, clientId="k1")

    assert (message.message_id, turn.id) == (first_message.message_id, first_turn.id)
    assert dispatched.ids == [first_turn.id]
    assert await user_messages(session_factory, conversation_id) == 1


async def test_a_prompt_to_a_busy_conversation_is_refused_and_leaves_no_message_and_no_dispatch(session_factory, chat):
    conversation_id, principal = chat
    dispatched = Dispatched()
    _, first_turn = await send(session_factory, principal, conversation_id, dispatched, clientId="a")

    with pytest.raises(TurnBusyError):
        await send(session_factory, principal, conversation_id, dispatched, clientId="b")

    assert await user_messages(session_factory, conversation_id) == 1
    assert dispatched.ids == [first_turn.id]


async def test_the_artifacts_mode_of_the_request_is_stored_on_the_message(session_factory, chat):
    conversation_id, principal = chat

    message, _ = await send(session_factory, principal, conversation_id, Dispatched(), ephemeralAgent={"artifacts": "shadcnui"})

    assert message.artifacts_mode == "shadcnui"


async def test_a_prompt_without_text_is_refused_before_anything_is_stored(session_factory, chat):
    conversation_id, principal = chat
    dispatched = Dispatched()

    with pytest.raises(Exception, match="text is required"):
        await send(session_factory, principal, conversation_id, dispatched, text="   ")

    assert await user_messages(session_factory, conversation_id) == 0
    assert dispatched.ids == []


async def test_the_client_request_id_is_the_idempotency_key_just_as_the_client_id_is(session_factory, chat):
    conversation_id, principal = chat
    dispatched = Dispatched()
    first_message, first_turn = await send(session_factory, principal, conversation_id, dispatched, clientRequestId="req-1")

    message, turn = await send(session_factory, principal, conversation_id, dispatched, clientRequestId="req-1")

    assert (message.message_id, turn.id) == (first_message.message_id, first_turn.id)
    assert dispatched.ids == [first_turn.id]
    assert await user_messages(session_factory, conversation_id) == 1


async def test_asking_again_queues_a_new_turn_for_the_same_message_and_stores_no_new_one(session_factory, chat):
    conversation_id, principal = chat
    dispatched = Dispatched()
    first, first_turn = await send(session_factory, principal, conversation_id, dispatched, messageId="question-id-0001")
    async with session_factory() as db:  # the first answer is over, so the conversation is free again
        stored = await db.get(SessionTurn, first_turn.id)
        stored.status = "succeeded"
        await db.commit()

    again, second_turn = await send(
        session_factory,
        principal,
        conversation_id,
        dispatched,
        messageId="question-id-0001",
        isRegenerate=True,
        clientRequestId="again-1",
    )

    assert again.message_id == first.message_id
    assert second_turn.id != first_turn.id
    assert second_turn.input_message_id == "question-id-0001"
    assert dispatched.ids == [first_turn.id, second_turn.id]
    assert await user_messages(session_factory, conversation_id) == 1


async def test_asking_again_about_a_message_that_is_not_there_is_an_ordinary_new_message(session_factory, chat):
    conversation_id, principal = chat

    message, _ = await send(
        session_factory, principal, conversation_id, Dispatched(), messageId="never-seen-id-01", isRegenerate=True
    )

    assert message.message_id == "never-seen-id-01"
    assert await user_messages(session_factory, conversation_id) == 1


async def test_a_message_id_the_client_chose_is_the_id_the_message_is_stored_under(session_factory, chat):
    conversation_id, principal = chat

    message, turn = await send(session_factory, principal, conversation_id, Dispatched(), messageId="client-chosen-id-1")

    assert message.message_id == "client-chosen-id-1"
    assert turn.input_message_id == "client-chosen-id-1"


@pytest.mark.parametrize("bad", ["short", "has spaces in it", "x" * 65, "semi;colon-id", 12345678])
async def test_a_message_id_that_is_not_acceptable_is_refused_and_nothing_is_stored(session_factory, chat, bad):
    conversation_id, principal = chat
    dispatched = Dispatched()

    with pytest.raises(ValidationError):
        await send(session_factory, principal, conversation_id, dispatched, messageId=bad)

    assert await user_messages(session_factory, conversation_id) == 0
    assert dispatched.ids == []


async def test_a_message_id_that_is_taken_is_refused_with_a_conflict_and_leaves_the_first_message_alone(
    session_factory, make_conversation, chat
):
    conversation_id, principal = chat
    first, _ = await send(session_factory, principal, conversation_id, Dispatched(), messageId="taken-message-id")
    other_id = await make_conversation()
    async with session_factory() as db:
        other = await db.get(Conversation, other_id)
        db.add(ProjectMember(project_id=other.project_id, user_id=other.created_by, role=ProjectRole.OWNER.value))
        await db.commit()
        other_principal = SimpleNamespace(user_id=other.created_by)
    dispatched = Dispatched()

    with pytest.raises(ResourceExistsError):
        await send(session_factory, other_principal, other_id, dispatched, messageId="taken-message-id")

    assert first.message_id == "taken-message-id"
    assert await user_messages(session_factory, other_id) == 0
    assert dispatched.ids == []
