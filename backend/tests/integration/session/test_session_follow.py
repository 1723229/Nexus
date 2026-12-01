"""Following a conversation over one connection, on the real test-stack PostgreSQL: a slow reader, a lost frame, a repeat.

The follower reads the real journal; the bus is an in-process one that no Redis feeds, so frames are handed to the follower
the way the listener would hand them.
"""

import json

from src.modules.session.bus import SessionBus
from src.modules.session.connection import ConnectionWriter
from src.modules.session.follow import Follower
from src.modules.session.journal import JournalWriter, NewEvent


async def add(session_factory, conversation_id, first, last, size=200):
    writer = JournalWriter(session_factory)
    for number in range(first, last + 1):
        event = NewEvent(event_id=f"e{number}", event_type="note", payload={"n": number, "pad": "x" * size})
        await writer.append(conversation_id, event)


class Sent:
    def __init__(self):
        self.frames = []

    async def __call__(self, text):
        self.frames.append(json.loads(text))

    @property
    def seqs(self):
        return [frame["event"]["seq"] for frame in self.frames if frame["type"] == "durable"]


async def drain(writer):
    writer.finish()
    await writer.run()


async def test_a_client_too_slow_to_read_overflows_and_resumes_from_its_last_seq_without_loss(
    session_factory, make_conversation
):
    conversation_id = await make_conversation()
    await add(session_factory, conversation_id, 1, 20)
    source = SessionBus()
    sent = Sent()
    slow = ConnectionWriter(sent, max_pending=1500)
    follower = Follower(conversation_id, slow, session_factory, source=source, page=5)

    await follower.start(-1)
    follower.stop()
    await drain(slow)

    assert slow.overflowed.is_set()
    got = sent.seqs
    assert got and len(got) < 20
    assert got == list(range(1, len(got) + 1)), "what was sent is in order with no hole"
    resumed = Sent()
    fast = ConnectionWriter(resumed)
    again = Follower(conversation_id, fast, session_factory, source=source, page=5)
    await again.start(got[-1])
    again.stop()
    await drain(fast)
    assert resumed.frames[0]["type"] == "sync" and resumed.frames[0]["replay_from"] == got[-1]
    assert got + resumed.seqs == list(range(1, 21))


async def test_a_lost_live_frame_is_read_from_the_journal_and_a_repeat_is_ignored(session_factory, make_conversation):
    conversation_id = await make_conversation()
    await add(session_factory, conversation_id, 1, 3)
    sent = Sent()
    writer = ConnectionWriter(sent)
    follower = Follower(conversation_id, writer, session_factory, source=SessionBus())
    await follower.start(None)
    await add(session_factory, conversation_id, 4, 5)

    await follower._on_frame({"type": "durable", "event": {"seq": 5}})
    assert follower._gap.is_set(), "a frame that skips ahead says one was lost"
    await follower._on_frame({"type": "durable", "event": {"seq": 3}})
    await follower.catch_up()
    await follower._on_frame({"type": "durable", "event": {"seq": 5}})
    follower.stop()
    await drain(writer)

    assert sent.frames[0] == {"type": "sync", "last_seq": 3, "replay_from": None}
    assert sent.seqs == [4, 5]


async def test_frames_that_arrive_during_the_replay_are_sent_after_it_and_not_twice(session_factory, make_conversation):
    conversation_id = await make_conversation()
    await add(session_factory, conversation_id, 1, 4)
    sent = Sent()
    writer = ConnectionWriter(sent)
    follower = Follower(conversation_id, writer, session_factory, source=SessionBus())

    await follower._on_frame({"type": "durable", "event": {"seq": 4}})
    follower._unsubscribe = None
    await follower.start(0)
    await follower._on_frame({"type": "delta", "item_id": "i", "content": "x"})
    follower.stop()
    await drain(writer)

    assert sent.seqs == [1, 2, 3, 4]
    assert [frame["type"] for frame in sent.frames].count("delta") == 1
