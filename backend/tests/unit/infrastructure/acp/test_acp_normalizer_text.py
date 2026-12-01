"""Updates the way dsh sends them, through the turn normalizer: items, masking, usage and how a turn ends."""

import itertools

from acp.schema import (
    AgentMessageChunk,
    AgentThoughtChunk,
    ConfigOptionUpdate,
    SessionUpdateNotice,
    UsageUpdate,
    UserMessageChunk,
)

from src.infrastructure.acp.normalizer import TurnNormalizer
from src.infrastructure.acp.security import SecretMasker
from src.infrastructure.acp.stream import Delta, Durable, ItemAborted, ItemStarted

CLASSES = {
    "agent_message_chunk": AgentMessageChunk,
    "agent_thought_chunk": AgentThoughtChunk,
    "user_message_chunk": UserMessageChunk,
    "usage_update": UsageUpdate,
    "config_option_update": ConfigOptionUpdate,
    "notice": SessionUpdateNotice,
}


def wire(payload):
    """The update object the SDK hands the client for this wire payload."""
    return CLASSES[payload["sessionUpdate"]].model_validate(payload)


def make(*secrets):
    counter = itertools.count(1)
    return TurnNormalizer(SecretMasker(secrets), lambda: f"item-{next(counter)}")


def chunk(name, text, message_id):
    return wire({"sessionUpdate": name, "content": {"type": "text", "text": text}, "messageId": message_id})


def message(text, message_id="m1"):
    return chunk("agent_message_chunk", text, message_id)


def thought(text, message_id="m1"):
    return chunk("agent_thought_chunk", text, message_id)


def run(normalizer, *updates):
    out = []
    for update in updates:
        out += normalizer.feed(update)
    return out


def durables(emissions):
    return [item for item in emissions if isinstance(item, Durable)]


def names(emissions):
    return [type(item).__name__ for item in emissions]


def test_a_chunk_opens_an_item_streams_it_and_the_end_of_the_turn_commits_it():
    n = make()

    out = run(n, message("Hello "), message("world")) + n.end("completed")

    assert names(out) == ["ItemStarted", "Delta", "Delta", "Durable"]
    assert [(e.order, e.content) for e in out if isinstance(e, Delta)] == [(0, "Hello "), (1, "world")]
    (event,) = durables(out)
    assert (event.event_type, event.item_id, event.key) == ("assistant_text", "item-1", "item-1:end")
    assert event.payload == {"text": "Hello world", "message_id": "m1", "complete": True}
    assert n.answer_text == "Hello world"


def test_reasoning_and_answer_sharing_a_message_id_are_two_items_in_the_order_they_arrived():
    n = make()

    out = run(n, thought("17*23 = 391"), message("346")) + n.end("completed")

    assert [e.event_type for e in durables(out)] == ["assistant_reasoning", "assistant_text"]
    assert [e.item_id for e in out if isinstance(e, ItemStarted)] == ["item-1", "item-2"]
    assert n.answer_text == "346"


def test_a_new_message_id_starts_a_new_item_and_the_answer_joins_the_items():
    n = make()

    out = run(n, message("first", "a"), message("second", "b")) + n.end("completed")

    assert [e.payload["text"] for e in durables(out)] == ["first", "second"]
    assert n.answer_text == "first\n\nsecond"


def test_a_secret_split_across_two_chunks_never_appears_in_a_frame_or_an_event():
    n = make("hunter2secret")

    out = run(n, message("the key is hunt"), message("er2secret now")) + n.end("completed")

    streamed = "".join(e.content for e in out if isinstance(e, Delta))
    (event,) = durables(out)
    assert streamed == event.payload["text"] == "the key is [REDACTED] now"


def test_cancelling_commits_the_text_that_had_arrived_and_marks_it_incomplete():
    n = make()

    out = run(n, message("Working on")) + n.end("cancelled")

    (event,) = durables(out)
    assert event.payload["text"] == "Working on"
    assert event.payload["complete"] is False


def test_a_retry_aborts_the_open_item_and_the_next_one_belongs_to_a_higher_attempt():
    n = make()

    out = run(n, message("half")) + n.new_attempt()

    assert out[-1] == ItemAborted("item-1", 1, "retry")
    assert durables(out) == []
    again = run(n, message("whole")) + n.end("completed")
    assert n.attempt == 2
    assert [(e.item_id, e.attempt) for e in again if isinstance(e, ItemStarted)] == [("item-2", 2)]
    assert n.answer_text == "whole"


def test_a_turn_that_streamed_nothing_ends_with_nothing():
    assert make().end("completed") == []


def test_usage_updates_become_one_event_at_the_end_with_the_last_values():
    n = make()
    first = wire({"sessionUpdate": "usage_update", "used": 10, "size": 100})
    last = wire({"sessionUpdate": "usage_update", "used": 20, "size": 100, "cost": {"amount": 0.5, "currency": "USD"}})

    assert run(n, first, last) == []

    (event,) = durables(n.end("completed"))
    assert event.event_type == "usage"
    assert event.payload == {"used": 20, "size": 100, "cost": {"amount": 0.5, "currency": "USD"}}


def test_a_replayed_user_message_is_dropped():
    assert make().feed(wire({"sessionUpdate": "user_message_chunk", "content": {"type": "text", "text": "hi"}})) == []


def test_a_config_option_update_is_recorded_with_its_options():
    option = {"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "a"}
    option["options"] = [{"value": "a", "name": "A"}]

    (event,) = make().feed(wire({"sessionUpdate": "config_option_update", "configOptions": [option]}))

    assert event.event_type == "config_changed"
    assert [item["id"] for item in event.payload["config_options"]] == ["model"]


def test_an_update_with_no_dedicated_mapping_falls_back_to_raw():
    (event,) = make().feed(wire({"sessionUpdate": "notice", "severity": "info", "title": "hello"}))

    assert event.event_type == "raw"
    assert event.payload["update_type"] == "notice"
    assert event.payload["update"]["title"] == "hello"


def test_a_non_text_chunk_is_recorded_without_its_bytes():
    content = {"type": "image", "data": "AAAA", "mimeType": "image/png"}

    out = make().feed(wire({"sessionUpdate": "agent_message_chunk", "content": content, "messageId": "m1"}))

    (event,) = durables(out)
    assert (event.event_type, event.payload) == ("raw", {"update_type": "agent_message_chunk", "content_type": "image"})
