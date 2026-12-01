"""Runs the session actor against the scripted ACP agent, on the real test-stack PostgreSQL.

The agent is tests/fixtures/minimal_acp.py started as a real process, and what it saves in the workspace is what a
resumed session reads.  The journal, the turns and the messages live in the database.
"""

import asyncio
import json
import sys
import time
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select

from src.infrastructure.acp.providers import ProviderRegistry, ProviderSpec
from src.infrastructure.acp.stream import ItemStarted
from src.infrastructure.object_storage import MemoryObjectStorage
from src.modules.conversation.models import Conversation, ConversationMessage
from src.modules.session import turns
from src.modules.session.actor import SessionActor
from src.modules.session.journal import JournalWriter, NewEvent, read_events
from src.modules.session.models import SessionTurn

AGENT = Path(__file__).resolve().parents[3] / "fixtures" / "minimal_acp.py"
STATE_FILE = "minimal_acp_state.json"
WAIT = 20.0


class Frames:
    """The sink of the actor: keeps what it publishes besides the journal."""

    def __init__(self):
        self.frames = []
        self.commits = []

    async def transient(self, emission):
        self.frames.append(emission)

    async def committed(self, event):
        self.commits.append((event.seq, event.event_type))


class Harness:
    """Makes conversations, messages and turns, runs actors on them and reads back what they left."""

    def __init__(self, session_factory, in_session, make_conversation, root):
        self.session_factory = session_factory
        self._in_session = in_session
        self._make_conversation = make_conversation
        self.root = root
        self.sink = Frames()
        self.storage = MemoryObjectStorage()
        self.registry = ProviderRegistry([ProviderSpec("mock", "Mock", (sys.executable, str(AGENT)))])

    def actor(self, **options):
        defaults = {
            "registry": self.registry,
            "storage": self.storage,
            "workspace_root": self.root,
            "sink": self.sink,
            "owner": "actor-a",
            "auto_approve": False,
            "idle_limit": 60.0,
            "retry_delays": (),
            "poll": 0.05,
        }
        return SessionActor(self.session_factory, **{**defaults, **options})

    async def conversation(self):
        return await self._make_conversation()

    async def prompt(self, conversation_id, text, *, turn=None, **message):
        """Store a user message and a queued turn for it; the id of the turn."""
        message_id = "u" + uuid4().hex[:12]
        async with self.session_factory() as db:
            conversation = await db.get(Conversation, conversation_id)
            highest = await db.scalar(
                select(func.max(ConversationMessage.sequence)).where(ConversationMessage.conversation_id == conversation_id)
            )
            db.add(
                ConversationMessage(
                    conversation_id=conversation_id,
                    sequence=(highest or 0) + 1,
                    role="user",
                    content=text,
                    created_by=conversation.created_by,
                    message_id=message_id,
                    **message,
                )
            )
            await db.commit()
        created, _ = await self._in_session(turns.create, conversation_id, "mock", input_message_id=message_id, **(turn or {}))
        return created.id

    async def run(self, conversation_id, text, *, actor=None, turn=None, **message):
        turn_id = await self.prompt(conversation_id, text, turn=turn, **message)
        await (actor or self.actor()).run(turn_id)
        return turn_id

    async def row(self, conversation_id):
        async with self.session_factory() as db:
            return await db.get(Conversation, conversation_id)

    async def events(self, conversation_id):
        async with self.session_factory() as db:
            return await read_events(db, conversation_id, after_seq=0, limit=200)

    async def replies(self, conversation_id):
        async with self.session_factory() as db:
            rows = await db.scalars(
                select(ConversationMessage)
                .where(ConversationMessage.conversation_id == conversation_id, ConversationMessage.role == "assistant")
                .order_by(ConversationMessage.sequence)
            )
            return list(rows)

    async def saved(self, conversation_id):
        """What the scripted agent saved in the workspace: each session with what it was asked and answered."""
        row = await self.row(conversation_id)
        return json.loads((Path(row.session_cwd) / STATE_FILE).read_text(encoding="utf-8"))

    async def decide(self, conversation_id, turn_id, request_id, option_id):
        """Write the decision of a person about a permission request, as the command handler of the API will."""
        event = NewEvent(
            event_id=f"decision:{request_id}:{option_id}",
            event_type="permission_decision",
            payload={"request_id": request_id, "option_id": option_id},
            turn_id=turn_id,
        )
        await JournalWriter(self.session_factory).append(conversation_id, event)

    async def until(self, check, timeout=WAIT):
        deadline = time.monotonic() + timeout
        while not await check():
            assert time.monotonic() < deadline, "the condition was not reached in time"
            await asyncio.sleep(0.05)

    async def has_event(self, conversation_id, event_type):
        return event_type in self.kinds(await self.events(conversation_id))

    async def has_status(self, turn_id, status):
        async with self.session_factory() as db:
            return await db.scalar(select(SessionTurn.status).where(SessionTurn.id == turn_id)) == status

    async def reasoning_open(self):
        return any(isinstance(frame, ItemStarted) and frame.kind == "reasoning" for frame in self.sink.frames)

    @staticmethod
    def kinds(events):
        return [event.event_type for event in events]

    @staticmethod
    def payload(event):
        return json.loads(event.payload_json)


@pytest.fixture
def harness(session_factory, in_session, make_conversation, tmp_path):
    return Harness(session_factory, in_session, make_conversation, tmp_path / "workspaces")
