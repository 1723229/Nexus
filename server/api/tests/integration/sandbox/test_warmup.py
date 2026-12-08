"""Warm-up starts the real Claude Code or Codex adapter ahead of the first message.

Each timed turn uses a dedicated sandbox and home directory, matching platform provisioning.
``POST .../warmup`` moves session creation out of the first message path.
"""

import asyncio
import json
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from statistics import median

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from websockets.asyncio.client import connect

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SESSION_KEY = "warmup-session-key"
SECRET_KEY = "warmup-engine-secret-key"
TERMINAL_STATUSES = {"finished", "error", "stuck"}
ALIVE_TIMEOUT_SECONDS = 90
ROUND_TIMEOUT_SECONDS = 240


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.fail(f"{name} is not set; the test model needs it in the environment (.env is git-ignored)")

    return value


def _writable_dir(path: Path) -> Path:
    path.mkdir(parents=True)
    path.chmod(0o777)

    return path


@pytest.fixture(scope="module")
def daemon() -> docker.DockerClient:
    reason = unavailable()
    if reason is not None:
        pytest.fail(f"the Docker daemon cannot be used: {reason}")

    client = docker.from_env()
    try:
        client.images.get(IMAGE)
    except ImageNotFound:
        pytest.fail(f"{IMAGE} is not built on this host; run sandbox/build.sh from the repository root")

    return client


def _spec(directory: Path) -> LaunchSpec:
    state = _writable_dir(directory / "state")
    workspace = _writable_dir(directory / "workspace")

    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        environment={
            "NEXUS_SESSION_API_KEYS_0": SESSION_KEY,
            "NEXUS_SECRET_KEY": SECRET_KEY,
            "NEXUS_CONVERSATIONS_PATH": str(_writable_dir(state / "conversations")),
            "NEXUS_PERSISTENCE_DIR": str(_writable_dir(state / "persistence")),
            "HOME": str(_writable_dir(state / "home")),
        },
        mounts=(Mount(source=str(state), target=str(state)), Mount(source=str(workspace), target="/workspace")),
        labels={"nexus.test": "warmup"},
    )


@asynccontextmanager
async def _engine(daemon: docker.DockerClient, spec: LaunchSpec) -> AsyncIterator[httpx.AsyncClient]:
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    running = await driver.launch(spec)
    try:
        async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": SESSION_KEY}, timeout=60) as http:
            for _ in range(ALIVE_TIMEOUT_SECONDS):
                try:
                    if (await http.get("/alive")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1)
            else:
                pytest.fail(f"the engine did not answer /alive within {ALIVE_TIMEOUT_SECONDS} seconds")

            yield http
    finally:
        try:
            await asyncio.to_thread(daemon.api.remove_container, running.container_id, force=True)
        except NotFound:
            pass


@pytest_asyncio.fixture
async def engine(daemon: docker.DockerClient, tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    async with _engine(daemon, _spec(tmp_path)) as http:
        yield http


async def _create(http: httpx.AsyncClient, executor: str = "codex") -> str:
    api_key = _required("NEXUS_TEST_LLM_API_KEY")
    model = _required("NEXUS_TEST_LLM_MODEL")
    if executor == "codex":
        base_url = _required("NEXUS_TEST_LLM_OPENAI_BASE_URL")
        credentials = {
            "OPENAI_API_KEY": api_key,
            "OPENAI_BASE_URL": base_url,
            "CODEX_CONFIG": json.dumps({"model": model, "openai_base_url": base_url}),
        }
    else:
        credentials = {
            "ANTHROPIC_API_KEY": api_key,
            "ANTHROPIC_BASE_URL": _required("NEXUS_TEST_LLM_ANTHROPIC_BASE_URL"),
        }
    conversation_id = str(uuid.uuid4())
    created = await http.post(
        "/api/conversations",
        json={
            "conversation_id": conversation_id,
            "workspace": {"working_dir": "/workspace"},
            "agent_settings": {"agent_kind": "acp", "acp_server": executor, "acp_model": model},
            "secrets": {name: {"kind": "StaticSecret", "value": value} for name, value in credentials.items()},
        },
    )
    assert created.status_code == 201, created.text[:500]

    return conversation_id


async def _round(http: httpx.AsyncClient, conversation_id: str, prompt: str) -> tuple[float, str]:
    """Measure the first visible text on the socket and verify the terminal state through HTTP."""
    endpoint = http.base_url.copy_with(scheme="ws", path=f"/sockets/session/{conversation_id}")
    async with connect(str(endpoint), additional_headers={"x-session-api-key": SESSION_KEY}, proxy=None) as socket:
        async with asyncio.timeout(30):
            while json.loads(await socket.recv()).get("type") != "sync":
                pass

        async def first_text_at() -> float:
            async with asyncio.timeout(ROUND_TIMEOUT_SECONDS):
                while True:
                    frame = json.loads(await socket.recv())
                    if frame.get("type") == "delta" and frame.get("kind") == "text" and frame.get("content", "").strip():
                        return time.monotonic()
                    event = frame.get("event", {})
                    if event.get("key") == "execution_status" and event.get("value") in {"error", "stuck"}:
                        pytest.fail(f"the turn ended with {event['value']} before streaming text")

        started = time.monotonic()
        async with asyncio.TaskGroup() as turn:
            first_text = turn.create_task(first_text_at())
            sent = await http.post(
                f"/api/conversations/{conversation_id}/events",
                json={"role": "user", "content": [{"type": "text", "text": prompt}], "run": True},
            )
            assert sent.status_code == 200, sent.status_code
        first_text_seconds = first_text.result() - started
    status = None
    while time.monotonic() - started < ROUND_TIMEOUT_SECONDS:
        info = await http.get(f"/api/conversations/{conversation_id}")
        assert info.status_code == 200, info.text[:500]
        status = str(info.json()["execution_status"])
        if status in TERMINAL_STATUSES:
            return first_text_seconds, status
        await asyncio.sleep(0.5)

    pytest.fail(f"the round did not finish within {ROUND_TIMEOUT_SECONDS} seconds, last status {status!r}")


async def _runtime_events(http: httpx.AsyncClient, conversation_id: str) -> list[dict]:
    found = await http.get(f"/api/conversations/{conversation_id}/events/search", params={"limit": 100})
    assert found.status_code == 200, found.text[:300]
    items: list[dict] = found.json()["items"]

    return items


@pytest.mark.parametrize("executor", ["claude-code", "codex"])
async def test_warming_up_starts_the_agent_before_any_message(engine, executor):
    conversation_id = await _create(engine, executor)
    before = await _runtime_events(engine, conversation_id)

    warmed = await engine.post(f"/api/conversations/{conversation_id}/warmup")

    assert warmed.status_code == 200, warmed.text[:300]
    after = await _runtime_events(engine, conversation_id)
    assert {item.get("kind") for item in after} - {item.get("kind") for item in before}
    assert not [item for item in after if item.get("kind") == "MessageEvent"]


async def test_warming_up_twice_and_at_the_same_time_starts_one_agent(engine):
    conversation_id = await _create(engine)

    answers = await asyncio.gather(*[engine.post(f"/api/conversations/{conversation_id}/warmup") for _ in range(6)])

    assert {answer.status_code for answer in answers} == {200}
    prompts = [item for item in await _runtime_events(engine, conversation_id) if item.get("kind") == "SystemPromptEvent"]
    assert len(prompts) == 1


async def test_an_unknown_conversation_is_404_and_a_malformed_id_is_422(engine):
    assert (await engine.post(f"/api/conversations/{uuid.uuid4()}/warmup")).status_code == 404
    assert (await engine.post("/api/conversations/not-a-uuid/warmup")).status_code == 422


@pytest.mark.parametrize("executor", ["claude-code", "codex"])
async def test_a_warmed_conversation_still_runs_a_real_round_to_the_end(engine, tmp_path, executor):
    conversation_id = await _create(engine, executor)
    assert (await engine.post(f"/api/conversations/{conversation_id}/warmup")).status_code == 200
    workspace = tmp_path / "workspace"
    prompt = "Run exactly this shell command and then reply with the single word DONE: echo warmed > /workspace/warmed.txt"

    _, status = await _round(engine, conversation_id, prompt)

    assert status == "finished", status
    assert (workspace / "warmed.txt").read_text().strip() == "warmed"


def _session_was_created(directory: Path, conversation_id: str) -> bool:
    path = directory / "state" / "conversations" / uuid.UUID(conversation_id).hex / "base_state.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    return bool(saved["agent_state"].get("acp_session_id"))


async def _sample(daemon, directory: Path, executor: str, *, warm: bool) -> tuple[float, float]:
    # Production is one conversation per sandbox. Neither arm can leave adapter cache or state in the other's HOME.
    async with _engine(daemon, _spec(directory)) as http:
        conversation_id = await _create(http, executor)
        assert not _session_was_created(directory, conversation_id)
        warmup_seconds = 0.0
        if warm:
            started = time.monotonic()
            assert (await http.post(f"/api/conversations/{conversation_id}/warmup")).status_code == 200
            warmup_seconds = time.monotonic() - started
            assert _session_was_created(directory, conversation_id)

        # A unique marker verifies that the result corresponds to this request, not a previous test prompt.
        marker = f"QA-{uuid.uuid4().hex[:8]}"
        first_text, status = await _round(http, conversation_id, f"Reply only with {marker}. Do not run any tool.")
        assert status == "finished", status
        assert _session_was_created(directory, conversation_id)
        events = await _runtime_events(http, conversation_id)
        assert any(
            event["source"] == "agent"
            and (
                (event["kind"] == "MessageEvent" and marker in str(event.get("llm_message")))
                or (event.get("tool_name") == "finish" and marker in str(event.get("action")))
            )
            for event in events
        ), "the finished turn did not return its marker"
        return first_text, warmup_seconds


@pytest.mark.parametrize("executor", ["claude-code", "codex"])
async def test_warmup_lowers_first_text_latency_over_five_paired_turns(daemon, tmp_path, executor, record_property):
    cold_times = []
    warmed_times = []
    warmup_times = []
    for trial in range(5):
        for warm in (True, False) if trial % 2 else (False, True):
            first_text, warmup = await _sample(daemon, tmp_path / f"{trial}-{warm}", executor, warm=warm)
            if warm:
                warmed_times.append(first_text)
                warmup_times.append(warmup)
            else:
                cold_times.append(first_text)

    saved = [cold - warm for cold, warm in zip(cold_times, warmed_times, strict=True)]
    samples = [round(value, 3) for value in saved]
    gain = median(saved)
    record_property("cold_first_text_seconds", json.dumps([round(value, 3) for value in cold_times]))
    record_property("warmed_first_text_seconds", json.dumps([round(value, 3) for value in warmed_times]))
    record_property("warmed_setup_seconds", json.dumps([round(value, 3) for value in warmup_times]))
    record_property("median_first_text_savings_seconds", round(gain, 3))
    record_property("paired_savings_seconds", json.dumps(samples))
    assert gain >= 1.0, f"{executor} first-text median saving was {gain:.2f}s: {samples}"
