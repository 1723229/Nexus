"""Shared pieces of the tests that run an AcpSession against the scripted agent in tests/fixtures/minimal_acp.py."""

import asyncio
import sys
from pathlib import Path

import pytest

from src.infrastructure.acp.local import LocalRuntime
from src.infrastructure.acp.session import AcpSession

AGENT = Path(__file__).resolve().parents[3] / "fixtures" / "minimal_acp.py"


class Recorder:
    """The platform side of the agent's callbacks: records what arrives and answers permission requests as told.

    ``choice`` is the option id answered to every permission request, and None cancels the request; ``delay`` is how
    long the person takes to decide.
    """

    def __init__(self, choice=None, delay=0.0):
        self.choice = choice
        self.delay = delay
        self.updates = []
        self.requests = []
        self.elicited = []

    async def update(self, update):
        self.updates.append(update)

    async def permission(self, tool_call, options):
        self.requests.append((tool_call.tool_call_id, [option.option_id for option in options]))
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.choice

    async def elicitation(self, message, mode):
        self.elicited.append(message)

    def said(self):
        return "".join(item.content.text for item in self.updates if item.session_update == "agent_message_chunk")

    def thought(self):
        return "".join(item.content.text for item in self.updates if item.session_update == "agent_thought_chunk")


@pytest.fixture
def new_recorder():
    return Recorder


@pytest.fixture
async def opener(tmp_path):
    opened = []

    async def open_session(handlers=None, *, restore="resume", env=None, **kwargs):
        kwargs.setdefault("startup_timeout", 60)
        environment = {"MINIMAL_ACP_STATE": str(tmp_path / "state.json"), "MINIMAL_ACP_RESTORE": restore, **(env or {})}
        session = await AcpSession.open(
            LocalRuntime(), [sys.executable, str(AGENT)], environment, tmp_path, handlers or Recorder(), **kwargs
        )
        opened.append(session)
        return session

    yield open_session
    for session in opened:
        await session.close()
