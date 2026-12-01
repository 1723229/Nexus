"""The permission gate on the real test-stack PostgreSQL: requests and decisions travel through the journal."""

import asyncio
import json
import time

import pytest
from acp.schema import PermissionOption, ToolCallUpdate

from src.infrastructure.acp.security import SecretMasker
from src.modules.session import turns
from src.modules.session.journal import JournalWriter, NewEvent, read_events
from src.modules.session.permissions import PermissionGate
from src.modules.session.recorder import TurnRecorder

ALLOW = PermissionOption.model_validate({"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"})
REJECT = PermissionOption.model_validate({"optionId": "reject-once", "name": "Reject", "kind": "reject_once"})
TOOL = ToolCallUpdate.model_validate({"toolCallId": "call_1", "title": "pwsh", "rawInput": {"command": "ls"}})


@pytest.fixture
def running_turn(session_factory, in_session, make_conversation):
    async def start(*secrets, **options):
        conversation_id = await make_conversation()
        turn, _ = await in_session(turns.create, conversation_id, "mock")
        await in_session(turns.claim, turn.id, "a")
        recorder = TurnRecorder(JournalWriter(session_factory), conversation_id, turn.id, SecretMasker(secrets))
        gate = PermissionGate(recorder, session_factory, conversation_id, turn.id, "a", poll=0.05, **options)
        return gate, conversation_id, turn.id

    return start


async def events_of(session_factory, conversation_id):
    async with session_factory() as db:
        return await read_events(db, conversation_id, after_seq=0, limit=100)


async def decide(session_factory, conversation_id, turn_id, request_id, option_id):
    event = NewEvent(
        event_id=f"decision:{request_id}:{option_id}",
        event_type="permission_decision",
        payload={"request_id": request_id, "option_id": option_id},
        turn_id=turn_id,
    )
    await JournalWriter(session_factory).append(conversation_id, event)


async def until(check, timeout=10.0):
    deadline = time.monotonic() + timeout
    while not await check():
        assert time.monotonic() < deadline, "the condition was not reached in time"
        await asyncio.sleep(0.02)


def has_status(stored_turn, turn_id, status):
    async def check():
        return (await stored_turn(turn_id)).status == status

    return check


def payloads(events, event_type):
    return [json.loads(event.payload_json) for event in events if event.event_type == event_type]


async def test_the_decision_is_what_the_agent_is_told_and_the_turn_waits_meanwhile(session_factory, running_turn, stored_turn):
    gate, conversation_id, turn_id = await running_turn()
    asking = asyncio.ensure_future(gate.ask(TOOL, [ALLOW, REJECT]))
    await until(has_status(stored_turn, turn_id, "waiting_user"))
    await decide(session_factory, conversation_id, turn_id, "call_1:1", "allow-once")

    assert await asyncio.wait_for(asking, 10) == "allow-once"

    events = await events_of(session_factory, conversation_id)
    assert [e.event_type for e in events] == ["permission_requested", "permission_decision", "permission_resolved"]
    assert payloads(events, "permission_requested") == [
        {
            "request_id": "call_1:1",
            "tool_call_id": "call_1",
            "title": "pwsh",
            "raw_input": {"command": "ls"},
            "options": [
                {"option_id": "allow-once", "name": "Allow once", "kind": "allow_once"},
                {"option_id": "reject-once", "name": "Reject", "kind": "reject_once"},
            ],
        }
    ]
    assert payloads(events, "permission_resolved") == [
        {"request_id": "call_1:1", "option_id": "allow-once", "outcome": "selected", "reason": "person"}
    ]
    assert (await stored_turn(turn_id)).status == "running"


async def test_a_decision_for_another_request_or_an_option_not_offered_is_ignored(session_factory, running_turn, stored_turn):
    gate, conversation_id, turn_id = await running_turn()
    asking = asyncio.ensure_future(gate.ask(TOOL, [ALLOW, REJECT]))
    await until(has_status(stored_turn, turn_id, "waiting_user"))

    await decide(session_factory, conversation_id, turn_id, "other:1", "allow-once")
    await decide(session_factory, conversation_id, turn_id, "call_1:1", "allow-always")
    await asyncio.sleep(0.3)
    assert not asking.done()
    await decide(session_factory, conversation_id, turn_id, "call_1:1", "reject-once")

    assert await asyncio.wait_for(asking, 10) == "reject-once"
    resolved = payloads(await events_of(session_factory, conversation_id), "permission_resolved")
    assert [(r["option_id"], r["outcome"]) for r in resolved] == [("reject-once", "selected")]


async def test_cancelling_the_turn_cancels_the_request_and_the_turn_goes_on_running(
    session_factory, running_turn, stored_turn, in_session
):
    gate, conversation_id, turn_id = await running_turn()
    asking = asyncio.ensure_future(gate.ask(TOOL, [ALLOW]))
    await until(has_status(stored_turn, turn_id, "waiting_user"))

    await in_session(turns.request_cancel, turn_id)

    assert await asyncio.wait_for(asking, 10) is None
    resolved = payloads(await events_of(session_factory, conversation_id), "permission_resolved")
    assert resolved == [{"request_id": "call_1:1", "option_id": None, "outcome": "cancelled", "reason": "cancelled"}]
    assert (await stored_turn(turn_id)).status == "running"


async def test_no_decision_in_time_cancels_the_request(session_factory, running_turn, stored_turn):
    gate, conversation_id, turn_id = await running_turn(timeout=0.3)

    assert await gate.ask(TOOL, [ALLOW]) is None

    resolved = payloads(await events_of(session_factory, conversation_id), "permission_resolved")
    assert (resolved[0]["outcome"], resolved[0]["reason"]) == ("cancelled", "timeout")
    assert (await stored_turn(turn_id)).status == "running"


async def test_auto_approve_picks_the_first_allow_option_without_waiting(session_factory, running_turn, stored_turn):
    gate, conversation_id, turn_id = await running_turn(auto_approve=True)

    assert await gate.ask(TOOL, [REJECT, ALLOW]) == "allow-once"

    events = await events_of(session_factory, conversation_id)
    assert [e.event_type for e in events] == ["permission_requested", "permission_resolved"]
    assert payloads(events, "permission_resolved")[0]["reason"] == "auto"
    assert (await stored_turn(turn_id)).status == "running"


async def test_auto_approve_with_nothing_to_allow_still_waits_for_a_person(session_factory, running_turn):
    gate, conversation_id, _ = await running_turn(auto_approve=True, timeout=0.3)

    assert await gate.ask(TOOL, [REJECT]) is None

    resolved = payloads(await events_of(session_factory, conversation_id), "permission_resolved")
    assert resolved[0]["reason"] == "timeout"


async def test_each_request_of_a_turn_has_its_own_id(session_factory, running_turn):
    gate, conversation_id, _ = await running_turn(auto_approve=True)

    await gate.ask(TOOL, [ALLOW])
    await gate.ask(TOOL, [ALLOW])

    requested = payloads(await events_of(session_factory, conversation_id), "permission_requested")
    assert [r["request_id"] for r in requested] == ["call_1:1", "call_1:2"]


async def test_a_secret_in_the_request_never_reaches_the_journal(session_factory, running_turn):
    gate, conversation_id, _ = await running_turn("hunter2secret", auto_approve=True)
    risky = ToolCallUpdate.model_validate({"toolCallId": "c", "title": "pwsh", "rawInput": {"command": "echo hunter2secret"}})

    await gate.ask(risky, [ALLOW])

    text = " ".join(e.payload_json for e in await events_of(session_factory, conversation_id))
    assert "hunter2secret" not in text
    assert "[REDACTED]" in text
