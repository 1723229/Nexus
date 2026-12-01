"""TurnHandlers on the real test-stack PostgreSQL: what the agent's callbacks become in the journal."""

import json

import pytest
from acp.schema import AgentMessageChunk, PermissionOption, ToolCallUpdate

from src.infrastructure.acp.security import SecretMasker
from src.modules.session import turns
from src.modules.session.handlers import TurnHandlers
from src.modules.session.journal import JournalWriter, read_events
from src.modules.session.permissions import PermissionGate
from src.modules.session.recorder import TurnRecorder

ALLOW = PermissionOption.model_validate({"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"})
TOOL = ToolCallUpdate.model_validate({"toolCallId": "call_1", "title": "pwsh"})


def chunk(text):
    content = {"type": "text", "text": text}
    payload = {"sessionUpdate": "agent_message_chunk", "content": content, "messageId": "m1"}
    return AgentMessageChunk.model_validate(payload)


@pytest.fixture
def start(session_factory, in_session, make_conversation):
    async def make(*secrets):
        conversation_id = await make_conversation()
        turn, _ = await in_session(turns.create, conversation_id, "mock")
        await in_session(turns.claim, turn.id, "a")
        recorder = TurnRecorder(JournalWriter(session_factory), conversation_id, turn.id, SecretMasker(secrets))
        gate = PermissionGate(recorder, session_factory, conversation_id, turn.id, "a", auto_approve=True, poll=0.05)
        return TurnHandlers(recorder, gate), recorder, conversation_id

    return make


async def events_of(session_factory, conversation_id):
    async with session_factory() as db:
        return await read_events(db, conversation_id, after_seq=0, limit=100)


async def test_updates_permissions_and_elicitations_each_reach_their_place_in_the_journal(session_factory, start):
    handlers, recorder, conversation_id = await start()

    await handlers.update(chunk("Hello"))
    assert await handlers.permission(TOOL, [ALLOW]) == "allow-once"
    await handlers.elicitation("Pick one", "form")
    await recorder.end("completed")

    events = await events_of(session_factory, conversation_id)
    kinds = [event.event_type for event in events]
    assert kinds == ["permission_requested", "permission_resolved", "elicitation_requested", "assistant_text"]
    assert json.loads(events[2].payload_json) == {"message": "Pick one", "mode": "form"}
    assert json.loads(events[3].payload_json)["text"] == "Hello"


async def test_a_secret_in_an_elicitation_never_reaches_the_journal(session_factory, start):
    handlers, _, conversation_id = await start("hunter2secret")

    await handlers.elicitation("Enter hunter2secret to go on", {"note": "hunter2secret"})

    text = " ".join(event.payload_json for event in await events_of(session_factory, conversation_id))
    assert "hunter2secret" not in text
    assert "[REDACTED]" in text
