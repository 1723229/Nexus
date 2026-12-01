"""The REST history of a conversation's durable events, on the real test-stack PostgreSQL.

The route function is called with a real session and a principal, so what is checked is the paging, the filter, the
damaged-row handling and the access rule, with no stand-in for the database.
"""

from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import update

from src.modules.common.exceptions import ResourceNotFoundError
from src.modules.conversation.models import Conversation
from src.modules.project.models import ProjectMember
from src.modules.project.policy import ProjectRole
from src.modules.session import turns
from src.modules.session.journal import JournalWriter, NewEvent
from src.modules.session.models import SessionEvent
from src.modules.session.routes import list_events


async def member_of(session_factory, conversation_id):
    """The principal of the conversation's creator, made a member of its project."""
    async with session_factory() as db:
        conversation = await db.get(Conversation, conversation_id)
        db.add(ProjectMember(project_id=conversation.project_id, user_id=conversation.created_by, role=ProjectRole.OWNER.value))
        await db.commit()
        return SimpleNamespace(user_id=conversation.created_by)


@pytest_asyncio.fixture
async def journal(session_factory, make_conversation):
    """A conversation with five events, seq 1 to 5, and the principal that may read it."""
    conversation_id = await make_conversation()
    principal = await member_of(session_factory, conversation_id)
    writer = JournalWriter(session_factory)
    for number in range(1, 6):
        await writer.append(conversation_id, NewEvent(event_id=f"e{number}", event_type="note", payload={"n": number}))
    return conversation_id, principal


async def page(session_factory, principal, conversation_id, **query):
    params = {"after_seq": None, "before_seq": None, "limit": 100, "turn_id": None, **query}
    async with session_factory() as db:
        return await list_events(conversation_id, principal, db, **params)


def seqs(result):
    return [event["seq"] for event in result["events"]]


async def test_without_a_cursor_the_page_is_the_newest_events_oldest_first(session_factory, journal):
    conversation_id, principal = journal

    result = await page(session_factory, principal, conversation_id, limit=2)

    assert seqs(result) == [4, 5]
    assert (result["before_seq"], result["after_seq"], result["has_more"]) == (4, 5, True)
    assert result["events"][0]["payload"] == {"n": 4}
    assert result["events"][0]["event_type"] == "note"


async def test_before_seq_pages_back_through_the_history_until_it_runs_out(session_factory, journal):
    conversation_id, principal = journal

    older = await page(session_factory, principal, conversation_id, before_seq=4, limit=2)
    oldest = await page(session_factory, principal, conversation_id, before_seq=2, limit=5)

    assert (seqs(older), older["has_more"]) == ([2, 3], True)
    assert (seqs(oldest), oldest["has_more"]) == ([1], False)


async def test_after_seq_pages_forward_and_says_when_the_end_is_reached(session_factory, journal):
    conversation_id, principal = journal

    first = await page(session_factory, principal, conversation_id, after_seq=0, limit=2)
    second = await page(session_factory, principal, conversation_id, after_seq=first["after_seq"], limit=2)
    last = await page(session_factory, principal, conversation_id, after_seq=second["after_seq"], limit=2)

    assert (seqs(first), first["has_more"]) == ([1, 2], True)
    assert (seqs(second), second["has_more"]) == ([3, 4], True)
    assert (seqs(last), last["has_more"]) == ([5], False)


async def test_a_page_that_ends_at_the_end_of_the_history_has_no_more(session_factory, journal):
    conversation_id, principal = journal

    result = await page(session_factory, principal, conversation_id, limit=5)

    assert (seqs(result), result["has_more"]) == ([1, 2, 3, 4, 5], False)


async def test_an_empty_history_is_an_empty_page_that_keeps_the_cursor_it_was_given(session_factory, make_conversation):
    conversation_id = await make_conversation()
    principal = await member_of(session_factory, conversation_id)

    result = await page(session_factory, principal, conversation_id, after_seq=7)

    assert result == {"events": [], "before_seq": None, "after_seq": 7, "has_more": False}


async def test_the_turn_filter_returns_only_the_events_of_that_turn(session_factory, in_session, journal):
    conversation_id, principal = journal
    turn, _ = await in_session(turns.create, conversation_id, "mock")
    writer = JournalWriter(session_factory)
    for name in ("started", "finished"):
        await writer.append(
            conversation_id,
            NewEvent(event_id=f"{turn.id}:{name}", event_type=f"turn_{name}", payload={}, turn_id=turn.id),
        )

    result = await page(session_factory, principal, conversation_id, turn_id=turn.id)

    assert seqs(result) == [6, 7]
    assert {event["turn_id"] for event in result["events"]} == {turn.id}


async def test_a_damaged_payload_costs_its_own_row_and_not_the_page(session_factory, journal):
    conversation_id, principal = journal
    async with session_factory() as db:
        await db.execute(
            update(SessionEvent)
            .where(SessionEvent.conversation_id == conversation_id, SessionEvent.seq == 3)
            .values(payload_json="{")
        )
        await db.commit()

    result = await page(session_factory, principal, conversation_id)

    assert seqs(result) == [1, 2, 3, 4, 5]
    assert [event["payload"] for event in result["events"]] == [{"n": 1}, {"n": 2}, None, {"n": 4}, {"n": 5}]


async def test_someone_outside_the_project_cannot_read_the_events(session_factory, make_conversation, journal):
    conversation_id, _ = journal
    other_id = await make_conversation()
    other = await member_of(session_factory, other_id)

    with pytest.raises(ResourceNotFoundError):
        await page(session_factory, other, conversation_id)


async def test_a_conversation_that_does_not_exist_is_not_found(session_factory, journal):
    _, principal = journal

    with pytest.raises(ResourceNotFoundError):
        await page(session_factory, principal, 2_000_000_000)
