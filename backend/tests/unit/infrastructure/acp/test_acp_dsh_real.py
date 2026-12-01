"""AcpSession, the turn normalizer and the default dsh launch command against the real dsh and the configured model.

These tests start the pinned dsh through its default command and spend model tokens, so they carry the ``dsh`` marker:
``pytest -m dsh`` runs only them and ``-m "not dsh"`` leaves them out.  A missing setting is a failure, not a skip.
dsh sends whole-text chunks, so incremental display is covered with the scripted agent instead.
"""

import asyncio
import time
from pathlib import Path

import pytest
from starlette.config import Config

from src.infrastructure.acp.local import LocalRuntime
from src.infrastructure.acp.normalizer import TurnNormalizer
from src.infrastructure.acp.providers import ProviderRegistry, build_providers
from src.infrastructure.acp.security import SecretMasker
from src.infrastructure.acp.session import AcpSession
from src.infrastructure.acp.stream import Delta, Durable, ItemStarted

pytestmark = pytest.mark.dsh

BACKEND = Path(__file__).resolve().parents[4]
IDLE = 300.0
SETTINGS = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")
WRITE_AND_LIST = (
    "Create a file named hello.txt in the current directory containing exactly: hi. "
    "Then run ls and tell me what it printed, in one sentence."
)


def read_settings() -> dict[str, str]:
    """The model settings from the environment or backend/.env.  Under pytest the application reads no .env file."""
    env_file = BACKEND / ".env"
    config = Config(env_file) if env_file.is_file() else Config()
    values = {name: config(name, default="") for name in SETTINGS}
    missing = [name for name, value in values.items() if not value]
    if missing:
        pytest.fail(f"the real dsh tests need {', '.join(missing)} in the environment or in backend/.env")
    return values


class Observed:
    """The platform side of the callbacks: feeds every update to a turn normalizer and allows what dsh asks to run."""

    def __init__(self, normalizer: TurnNormalizer) -> None:
        self.normalizer = normalizer
        self.updates = []
        self.emissions = []
        self.requests = []

    async def update(self, update):
        self.updates.append(update)
        self.emissions += self.normalizer.feed(update)

    async def permission(self, tool_call, options):
        self.requests.append(tool_call.tool_call_id)
        return next((option.option_id for option in options if option.kind == "allow_once"), None)

    async def elicitation(self, message, mode):
        return None

    def said(self):
        return "".join(item.content.text for item in self.updates if item.session_update == "agent_message_chunk")

    def finished(self):
        """Everything emitted so far plus what ending the turn emits."""
        return self.emissions + self.normalizer.end("completed")


class Dsh:
    def __init__(self, cwd: Path, settings: dict[str, str]) -> None:
        base = settings["LLM_BASE_URL"]
        self.cwd = cwd
        self.model = settings["LLM_MODEL"]
        self.secret = settings["LLM_API_KEY"]
        self.env = {
            "LLM_BASE_URL": base,
            "LLM_MODEL": self.model,
            "OPENAI_API_KEY": self.secret,
            "OPENAI_BASE_URL": base,
            "OPENAI_MODEL": self.model,
        }
        # The default launch command of the pinned dsh, routed to the platform model.
        self.argv = ProviderRegistry(build_providers("dsh", {}, platform_model=True)).get("dsh").command
        self.opened: list[AcpSession] = []

    def watch(self) -> Observed:
        return Observed(TurnNormalizer(SecretMasker([self.secret])))

    async def open(self, handlers: Observed, **kwargs) -> AcpSession:
        kwargs.setdefault("startup_timeout", 180)
        session = await AcpSession.open(LocalRuntime(), self.argv, self.env, self.cwd, handlers, **kwargs)
        self.opened.append(session)
        return session


@pytest.fixture
async def dsh(tmp_path):
    workspace = Dsh(tmp_path, read_settings())
    yield workspace
    for session in workspace.opened:
        await session.close()


def durables(emissions):
    return [item for item in emissions if isinstance(item, Durable)]


async def eventually(check, timeout):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "the condition was not reached in time"
        await asyncio.sleep(0.05)


async def test_a_real_turn_writes_a_file_runs_a_command_and_answers(dsh):
    watcher = dsh.watch()
    session = await dsh.open(watcher)

    stop = await session.prompt(WRITE_AND_LIST, idle_limit=IDLE)
    emissions = watcher.finished()

    assert stop == "end_turn"
    assert (dsh.cwd / "hello.txt").read_text(encoding="utf-8").strip() == "hi"
    events = durables(emissions)
    tools = [event for event in events if event.event_type == "tool_call"]
    finished = [event for event in tools if event.key.endswith(":finished")]
    assert {event.payload["category"] for event in finished} >= {"file_change", "terminal"}
    assert all(event.payload["status"] in {"completed", "failed"} for event in finished)
    assert len({event.payload["tool_call_id"] for event in finished}) == len(finished)
    write = next(event for event in finished if event.payload["category"] == "file_change")
    assert Path(write.payload["raw_input"]["file_path"]).name == "hello.txt"
    texts = [event for event in events if event.event_type == "assistant_text"]
    assert texts
    assert texts[-1].payload["text"].strip()
    assert events.index(texts[-1]) > events.index(tools[0])
    usage = [event for event in events if event.event_type == "usage"]
    assert usage
    assert usage[-1].payload["size"] > 0
    assert any(isinstance(item, ItemStarted) for item in emissions)
    assert any(isinstance(item, Delta) for item in emissions)
    assert dsh.secret not in repr([event.payload for event in events])


async def test_a_session_is_restored_in_a_new_process_with_what_was_said_before(dsh):
    first = await dsh.open(dsh.watch())
    await first.prompt(
        "Create a file named hello.txt in the current directory containing exactly: hi. Reply with the word done.",
        idle_limit=IDLE,
    )
    await first.close()
    assert not first.alive
    watcher = dsh.watch()

    second = await dsh.open(watcher, restore_id=first.session_id)
    await second.prompt("Which file did you create earlier? Answer with the file name only.", idle_limit=IDLE)

    assert second.restored
    assert second.features.restore == "resume"
    assert second.session_id == first.session_id
    assert "hello.txt" in watcher.said().lower()


async def test_the_model_option_names_the_configured_model_and_a_higher_effort_brings_reasoning(dsh):
    watcher = dsh.watch()
    session = await dsh.open(watcher)
    options = session.capabilities.options
    assert any(dsh.model in item.name for item in options.models)
    assert options.current_model in {item.value for item in options.models}
    assert options.current_effort == ""

    await session.set_effort("high")
    await session.prompt(
        "What is 17 * 23 minus 45? Think it through carefully before answering, then give only the number.",
        idle_limit=IDLE,
    )

    kinds = [event.event_type for event in durables(watcher.finished())]
    assert "assistant_reasoning" in kinds
    assert kinds.index("assistant_reasoning") < kinds.index("assistant_text")
    assert "346" in watcher.normalizer.answer_text


async def test_cancelling_a_real_turn_in_the_middle_of_a_command_stops_it_and_the_session_goes_on(dsh):
    watcher = dsh.watch()
    session = await dsh.open(watcher)
    running = asyncio.ensure_future(
        session.prompt("Run the shell command `Start-Sleep -Seconds 120`, wait for it, then reply done.", idle_limit=IDLE)
    )
    await eventually(lambda: any(item.session_update == "tool_call" for item in watcher.updates), 120)

    cancelled_at = time.monotonic()
    drained = await session.cancel()
    stop = await asyncio.wait_for(running, 30)

    assert drained is True
    assert stop == "cancelled"
    assert time.monotonic() - cancelled_at < 15
    assert session.reusable
    tools = [event for event in durables(watcher.normalizer.end("cancelled")) if event.event_type == "tool_call"]
    opened = {item.tool_call_id for item in watcher.updates if item.session_update == "tool_call"}
    closed = {event.payload["tool_call_id"] for event in durables(watcher.emissions) if event.key.endswith(":finished")}
    assert opened <= closed | {event.payload["tool_call_id"] for event in tools}
    assert await session.prompt("Reply with the single word ok.", idle_limit=IDLE) == "end_turn"
