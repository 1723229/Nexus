"""TurnRecorder on the real test-stack PostgreSQL: what an agent sends becomes ordered journal events, what streams does not."""

import json

import pytest
from acp.schema import AgentMessageChunk, ToolCallProgress, ToolCallStart, UsageUpdate

from src.infrastructure.acp.security import SecretMasker
from src.infrastructure.acp.stream import Delta, ItemAborted, ItemStarted
from src.modules.session import turns
from src.modules.session.journal import JournalWriter, read_events
from src.modules.session.recorder import MAX_EVENT_ID, TurnRecorder, event_id


class Sink:
    def __init__(self, fail=False):
        self.fail = fail
        self.frames = []
        self.commits = []

    async def transient(self, emission):
        self.frames.append(emission)
        if self.fail:
            raise RuntimeError("the transport broke")

    async def committed(self, event):
        self.commits.append((event.seq, event.event_type))
        if self.fail:
            raise RuntimeError("the transport broke")


def message(text, message_id="m1"):
    content = {"type": "text", "text": text}
    payload = {"sessionUpdate": "agent_message_chunk", "content": content, "messageId": message_id}
    return AgentMessageChunk.model_validate(payload)


def tool_start(tool_id, command):
    payload = {"sessionUpdate": "tool_call", "toolCallId": tool_id, "title": "pwsh", "kind": "other"}
    payload.update({"status": "in_progress", "rawInput": {"command": command}})
    return ToolCallStart.model_validate(payload)


def tool_done(tool_id):
    output = [{"type": "content", "content": {"type": "text", "text": "ok"}}]
    payload = {"sessionUpdate": "tool_call_update", "toolCallId": tool_id, "status": "completed", "content": output}
    return ToolCallProgress.model_validate(payload)


def usage(used):
    return UsageUpdate.model_validate({"sessionUpdate": "usage_update", "used": used, "size": 200000})


@pytest.fixture
def start_turn(session_factory, in_session, make_conversation):
    async def start(*secrets, sink=None):
        conversation_id = await make_conversation()
        turn, _ = await in_session(turns.create, conversation_id, "mock")
        sink = sink or Sink()
        recorder = TurnRecorder(JournalWriter(session_factory), conversation_id, turn.id, SecretMasker(secrets), sink)
        return recorder, sink, conversation_id, turn.id

    return start


@pytest.fixture
def stored(session_factory):
    async def read(conversation_id):
        async with session_factory() as db:
            return await read_events(db, conversation_id, after_seq=0, limit=100)

    return read


async def test_updates_become_ordered_journal_events_named_after_their_turn(start_turn, stored):
    recorder, _, conversation_id, turn_id = await start_turn()
    for update in (message("Let me look."), tool_start("c1", "ls"), tool_done("c1"), message("Done.", "m2"), usage(123)):
        await recorder.update(update)
    await recorder.end("completed")

    events = await stored(conversation_id)
    kinds = [(e.seq, e.event_type) for e in events]
    assert kinds == [(1, "assistant_text"), (2, "tool_call"), (3, "tool_call"), (4, "assistant_text"), (5, "usage")]
    assert {(e.turn_id, e.attempt_number) for e in events} == {(turn_id, 1)}
    assert [e.event_id for e in events[1:3]] == [f"{turn_id}:1:c1:started", f"{turn_id}:1:c1:finished"]
    texts = [json.loads(e.payload_json).get("text") for e in events if e.event_type == "assistant_text"]
    assert texts == ["Let me look.", "Done."]
    assert json.loads(events[4].payload_json) == {"used": 123, "size": 200000}
    assert recorder.last_seq == 5


async def test_streaming_pieces_are_published_never_stored_and_every_commit_is_announced(start_turn, stored):
    recorder, sink, conversation_id, _ = await start_turn()
    for update in (message("Hello "), message("world")):
        await recorder.update(update)
    await recorder.end("completed")

    events = await stored(conversation_id)
    assert [type(frame) for frame in sink.frames] == [ItemStarted, Delta, Delta]
    assert sink.frames[0].item_id == events[0].item_id
    assert sink.commits == [(1, "assistant_text")]
    assert json.loads(events[0].payload_json)["text"] == "Hello world"


async def test_a_note_with_the_same_key_is_stored_once_and_returns_the_stored_event(start_turn, stored):
    recorder, _, conversation_id, _ = await start_turn()

    first = await recorder.note("skills_loaded", {"skills": ["a"]}, key="skills")
    second = await recorder.note("skills_loaded", {"skills": ["a"]}, key="skills")

    assert second.seq == first.seq
    assert len(await stored(conversation_id)) == 1


async def test_a_secret_never_reaches_the_journal(start_turn, stored):
    recorder, _, conversation_id, _ = await start_turn("hunter2secret")

    await recorder.note("session_error", {"message": "token hunter2secret rejected"})
    await recorder.update(tool_start("c1", "echo hunter2secret"))

    text = " ".join(e.payload_json for e in await stored(conversation_id))
    assert "hunter2secret" not in text
    assert "[REDACTED]" in text


async def test_a_failing_transport_does_not_fail_the_turn_or_lose_events(start_turn, stored):
    sink = Sink(fail=True)
    recorder, _, conversation_id, _ = await start_turn(sink=sink)

    await recorder.update(message("hi"))
    await recorder.end("completed")

    assert [e.event_type for e in await stored(conversation_id)] == ["assistant_text"]
    assert sink.frames
    assert sink.commits


async def test_a_retry_aborts_the_open_item_and_later_events_carry_the_next_attempt(start_turn, stored):
    recorder, sink, conversation_id, turn_id = await start_turn()

    await recorder.update(message("half"))
    await recorder.new_attempt()
    await recorder.update(message("whole"))
    await recorder.end("completed")

    events = await stored(conversation_id)
    assert [(e.event_type, e.attempt_number) for e in events] == [("assistant_text", 2)]
    assert events[0].event_id.startswith(f"{turn_id}:2:")
    assert any(isinstance(frame, ItemAborted) and frame.attempt == 1 for frame in sink.frames)
    assert recorder.answer_text == "whole"


async def test_ending_a_cancelled_turn_stores_the_text_so_far_and_closes_open_tools_as_failed(start_turn, stored):
    recorder, _, conversation_id, _ = await start_turn()

    await recorder.update(tool_start("c1", "sleep 9"))
    await recorder.update(message("Working"))
    await recorder.end("cancelled")

    events = await stored(conversation_id)
    assert [e.event_type for e in events] == ["tool_call", "assistant_text", "tool_call"]
    text, tool = json.loads(events[1].payload_json), json.loads(events[2].payload_json)
    assert (text["text"], text["complete"]) == ("Working", False)
    assert (tool["status"], tool["interrupted"]) == ("failed", "cancelled")
    assert recorder.answer_text == "Working"


def test_an_event_id_names_turn_attempt_and_key_and_a_long_key_is_replaced_by_its_digest():
    assert event_id(7, 2, "call_1:finished") == "7:2:call_1:finished"
    long = event_id(7, 2, "x" * 500)
    assert len(long) <= MAX_EVENT_ID
    assert long == event_id(7, 2, "x" * 500)
    assert long != event_id(7, 2, "y" * 500)
