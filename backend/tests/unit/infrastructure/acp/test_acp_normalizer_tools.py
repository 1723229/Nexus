"""Tool calls the way dsh sends them: the name in title, rawInput on the first frame only, no diff for edits."""

import itertools

import pytest
from acp.schema import AgentMessageChunk, ToolCallProgress, ToolCallStart, UsageUpdate

from src.infrastructure.acp.normalizer import MAX_TEXT_CHARS, TurnNormalizer, tool_category
from src.infrastructure.acp.security import SecretMasker
from src.infrastructure.acp.stream import Durable

PATH = "C:/work/ws/hello.txt"


def make(*secrets):
    counter = itertools.count(1)
    return TurnNormalizer(SecretMasker(secrets), lambda: f"item-{next(counter)}")


def start(tool_id, title, raw_input=None, status="in_progress", kind="other"):
    payload = {"sessionUpdate": "tool_call", "toolCallId": tool_id, "title": title, "kind": kind, "status": status}
    if raw_input is not None:
        payload["rawInput"] = raw_input
    return ToolCallStart.model_validate(payload)


def progress(tool_id, status=None, text=None):
    payload = {"sessionUpdate": "tool_call_update", "toolCallId": tool_id}
    if status is not None:
        payload["status"] = status
    if text is not None:
        payload["content"] = [{"type": "content", "content": {"type": "text", "text": text}}]
    return ToolCallProgress.model_validate(payload)


def message(text, message_id="m1"):
    content = {"type": "text", "text": text}
    return AgentMessageChunk.model_validate(
        {"sessionUpdate": "agent_message_chunk", "content": content, "messageId": message_id}
    )


def usage(used):
    return UsageUpdate.model_validate({"sessionUpdate": "usage_update", "used": used, "size": 200000})


def run(normalizer, *updates):
    out = []
    for update in updates:
        out += normalizer.feed(update)
    return out


def durables(emissions):
    return [item for item in emissions if isinstance(item, Durable)]


@pytest.mark.parametrize(
    ("name", "title", "kind", "expected"),
    [
        (None, "pwsh", "other", "terminal"),
        (None, "bash", "other", "terminal"),
        (None, "write", "other", "file_change"),
        (None, "Write ", "other", "file_change"),
        (None, "read", "other", "tool"),
        (None, "skill", "other", "tool"),
        (None, "files_mcp_search", "other", "mcp"),
        (None, "Run it", "execute", "terminal"),
        (None, "Change it", "edit", "file_change"),
        ("write", "anything", "other", "file_change"),
        ("files_mcp_read", "read", "other", "mcp"),
    ],
)
def test_a_tool_is_classified_by_its_name_first_and_its_kind_second(name, title, kind, expected):
    assert tool_category(name, title, kind) == expected


def test_a_write_opens_with_its_raw_input_and_finishes_once_with_the_output():
    n = make()

    opened = run(n, start("call_1", "write", {"file_path": PATH, "content": "hi"}))
    finished = run(n, progress("call_1", "completed", "Created file"))

    (first,) = durables(opened)
    assert (first.event_type, first.key, first.item_kind) == ("tool_call", "call_1:started", "tool_call")
    assert first.payload["category"] == "file_change"
    assert first.payload["raw_input"] == {"file_path": PATH, "content": "hi"}
    assert first.payload["status"] == "in_progress"
    (last,) = durables(finished)
    assert last.key == "call_1:finished"
    assert last.payload["status"] == "completed"
    # The final frame carries no rawInput of its own, so the opening frame's is still there.
    assert last.payload["raw_input"] == {"file_path": PATH, "content": "hi"}
    assert last.payload["content"][0]["content"]["text"] == "Created file"


def test_progress_before_the_final_frame_emits_nothing_and_frames_after_it_are_ignored():
    n = make()
    run(n, start("call_1", "pwsh", {"command": "ls"}))

    assert run(n, progress("call_1", "in_progress", "partial output")) == []
    assert len(run(n, progress("call_1", "completed", "full output"))) == 1
    assert run(n, progress("call_1", "completed", "again")) == []


def test_a_tool_that_starts_already_finished_is_emitted_once():
    n = make()

    out = run(n, start("call_1", "read", {"file_path": PATH}, status="completed"), progress("call_1", "completed"))

    assert [item.key for item in durables(out)] == ["call_1:finished"]


def test_an_update_for_a_tool_never_seen_still_produces_its_event():
    (event,) = durables(run(make(), progress("ghost", "completed", "ok")))

    assert (event.key, event.payload["status"], event.payload["category"]) == ("ghost:finished", "completed", "tool")


def test_the_text_said_before_a_tool_call_is_committed_ahead_of_it():
    n = make()

    out = run(n, message("Let me write the file."), start("call_1", "write", {"file_path": PATH, "content": "hi"}))

    assert [item.event_type for item in durables(out)] == ["assistant_text", "tool_call"]
    assert durables(out)[0].payload["text"] == "Let me write the file."


def test_a_tool_cut_short_by_a_cancel_is_failed_and_says_why():
    n = make()
    run(n, start("call_1", "pwsh", {"command": "sleep 600"}))

    (event,) = durables(n.end("cancelled"))

    assert (event.key, event.payload["status"], event.payload["interrupted"]) == ("call_1:finished", "failed", "cancelled")


def test_a_tool_left_open_by_a_turn_that_completed_is_completed():
    n = make()
    run(n, start("call_1", "read", {"file_path": PATH}))

    (event,) = durables(n.end("completed"))

    assert event.payload["status"] == "completed"
    assert "interrupted" not in event.payload


def test_a_retry_closes_open_tools_as_failed_under_the_old_attempt():
    n = make()
    run(n, start("call_1", "pwsh", {"command": "ls"}))

    (closed,) = n.new_attempt()

    assert (closed.attempt, closed.key) == (1, "call_1:finished")
    assert (closed.payload["status"], closed.payload["interrupted"]) == ("failed", "retry")
    again = run(n, start("call_1", "pwsh", {"command": "ls"}))
    assert [(item.attempt, item.key) for item in durables(again)] == [(2, "call_1:started")]


def test_a_secret_in_the_input_or_the_output_never_reaches_an_event():
    n = make("s3cr3tvalue")

    out = run(
        n,
        start("call_1", "pwsh", {"command": "curl -H s3cr3tvalue http://x"}),
        progress("call_1", "completed", "token s3cr3tvalue"),
    )

    text = repr([item.payload for item in durables(out)])
    assert "s3cr3tvalue" not in text
    assert "[REDACTED]" in text


def test_a_very_long_output_is_cut_and_says_how_much():
    n = make()
    run(n, start("call_1", "pwsh", {"command": "cat big"}))

    (event,) = durables(run(n, progress("call_1", "completed", "x" * (MAX_TEXT_CHARS + 500))))

    shown = event.payload["content"][0]["content"]["text"]
    assert shown.endswith("[truncated 500 characters]")
    assert len(shown) < MAX_TEXT_CHARS + 100


def test_a_whole_dsh_turn_yields_tool_events_then_the_answer_then_the_usage():
    n = make()

    out = run(
        n,
        usage(9215),
        start("call_1", "write", {"file_path": PATH, "content": "hi"}),
        progress("call_1", "completed", "Created file"),
        usage(9330),
        start("call_2", "pwsh", {"command": "ls", "workdir": "C:/work/ws"}),
        progress("call_2", "completed", "hello.txt"),
        message("I created hello.txt and listed the directory."),
        usage(10063),
    )
    out += n.end("completed")

    events = durables(out)
    assert [item.event_type for item in events] == ["tool_call"] * 4 + ["assistant_text", "usage"]
    assert [item.key for item in events[:4]] == ["call_1:started", "call_1:finished", "call_2:started", "call_2:finished"]
    assert len({(item.attempt, item.key) for item in events}) == len(events)
    assert events[-1].payload == {"used": 10063, "size": 200000}
