"""How a turn ends in a real API process: failed, cancelled, and cut off by the death of the API itself.

The API is a uvicorn subprocess on the test-stack PostgreSQL and Redis, and the agent is the scripted
tests/fixtures/minimal_acp.py started by the application's own LocalRuntime.  No HTTP route cancels a turn yet (the
websocket stop command comes later), so the cancel is written to the database the way that command will.  The reclaim
of a turn whose worker died is the task the scheduler runs every minute, called here on the same database once the
lease has run out.
"""

import asyncio
import contextlib
import subprocess
import sys
import time

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool

from src.infrastructure.database.registry import import_models
from src.infrastructure.database.session import build_engine
from src.modules.session import tasks, turns
from src.modules.session.models import SessionTurn
from tests.e2e.test_api_process_turn import BACKEND, PASSWORD, WAIT, _environment, _events_until, _free_port, _reachable

DATABASE_URL = "postgresql+asyncpg://test:test@127.0.0.1:56532/test"
LEASE_WAIT = 180.0


@pytest.fixture(scope="module")
def environment(tmp_path_factory):
    for name, port in (("postgres", 56532), ("redis", 56380)):
        if not _reachable(port):
            pytest.fail(f"The test stack's {name} is not reachable on 127.0.0.1:{port}; start the stack first")
    return _environment(tmp_path_factory.mktemp("workspaces"))


@contextlib.contextmanager
def _server(environment, log_path):
    """A running API process and its base URL; the account the tests sign in with exists once it is ready."""
    port = _free_port()
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "src.interfaces.main:app", "--host", "127.0.0.1", "--port", str(port)],
            cwd=BACKEND,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        base = f"http://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + WAIT
            while True:
                if process.poll() is not None:
                    pytest.fail("The API process exited early:\n" + log_path.read_text(encoding="utf-8")[-4000:])
                try:
                    if httpx.get(base + "/health", timeout=2).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                if time.monotonic() > deadline:
                    pytest.fail("The API process was not ready in time:\n" + log_path.read_text(encoding="utf-8")[-4000:])
                time.sleep(0.5)
            seeded = subprocess.run(
                [sys.executable, "scripts/create_first_superuser.py"],
                cwd=BACKEND,
                env=environment,
                capture_output=True,
                text=True,
                timeout=120,
            )
            assert seeded.returncode == 0, seeded.stdout[-2000:] + seeded.stderr[-2000:]
            yield process, base
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    process.kill()


def _login(base):
    answer = httpx.post(base + "/api/auth/login", json={"username": "e2eadmin", "password": PASSWORD}, timeout=30)
    assert answer.status_code == 200, answer.text
    return {"Authorization": "Bearer " + answer.json()["token"]}


def _send(base, headers, text, client_id):
    sent = httpx.post(base + "/api/turns", json={"text": text, "clientId": client_id}, headers=headers, timeout=30)
    assert sent.status_code == 201, sent.text
    turn = sent.json()["turn"]
    return int(turn["conversationId"]), turn["id"]


def _replies(base, headers, conversation_id):
    messages = httpx.get(f"{base}/api/conversations/{conversation_id}/messages", headers=headers, timeout=30).json()
    return [message for message in messages if message["role"] == "assistant"]


def _finished(events):
    return next(event["payload"] for event in events if event["event_type"] == "turn_finished")


def _in_db(function):
    """Run function(session_factory) against the test-stack database from this process."""
    import_models()

    async def run():
        engine = build_engine(DATABASE_URL, poolclass=NullPool)
        try:
            return await function(async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False))
        finally:
            await engine.dispose()

    return asyncio.run(run())


async def _status(factory, turn_id):
    async with factory() as db:
        return await db.scalar(select(SessionTurn.status).where(SessionTurn.id == turn_id))


async def _cancel(factory, turn_id):
    async with factory() as db:
        await turns.request_cancel(db, turn_id)
        await db.commit()


def _wait_status(turn_id, wanted, timeout=WAIT):
    deadline = time.monotonic() + timeout
    while True:
        current = _in_db(lambda factory: _status(factory, turn_id))
        if current == wanted:
            return
        assert time.monotonic() < deadline, f"turn {turn_id} is {current}, not {wanted}"
        time.sleep(0.3)


def test_an_agent_that_fails_ends_the_turn_failed_and_still_leaves_a_reply(environment, tmp_path):
    with _server(environment, tmp_path / "api.log") as (_, base):
        headers = _login(base)
        conversation_id, _turn = _send(base, headers, "chunks part\nerror -32602", "end-failed")

        events = _events_until(base, headers, conversation_id, "turn_finished")

        finished = _finished(events)
        assert finished["status"] == "failed", finished
        (reply,) = _replies(base, headers, conversation_id)
        assert reply["error"]
        assert "part" in reply["content"]
        assert reply["message_id"] == finished["message_id"]


def test_a_cancelled_turn_ends_cancelled_and_still_leaves_a_reply(environment, tmp_path):
    with _server(environment, tmp_path / "api.log") as (_, base):
        headers = _login(base)
        conversation_id, turn_id = _send(base, headers, "hang", "end-cancelled")
        _wait_status(turn_id, "running")

        _in_db(lambda factory: _cancel(factory, turn_id))
        events = _events_until(base, headers, conversation_id, "turn_finished")

        finished = _finished(events)
        assert finished["status"] == "cancelled", finished
        (reply,) = _replies(base, headers, conversation_id)
        assert reply["message_id"] == finished["message_id"]
        assert _in_db(lambda factory: _status(factory, turn_id)) == "cancelled"


def test_a_turn_whose_api_process_died_is_reclaimed_as_failed_and_leaves_its_reply(environment, tmp_path):
    with _server(environment, tmp_path / "first.log") as (first, base):
        headers = _login(base)
        conversation_id, turn_id = _send(base, headers, "hang", "end-killed")
        _wait_status(turn_id, "running")
        first.kill()
        first.wait(timeout=20)

    deadline = time.monotonic() + LEASE_WAIT
    while turn_id not in _in_db(tasks.reclaim_stalled):
        assert time.monotonic() < deadline, "the lease of the killed turn never ran out"
        time.sleep(5)

    with _server(environment, tmp_path / "second.log") as (_, base):
        events = _events_until(base, headers, conversation_id, "turn_finished")
        finished = _finished(events)
        assert (finished["status"], finished["error_code"]) == ("failed", "lease_expired"), finished
        (reply,) = _replies(base, headers, conversation_id)
        assert reply["content"] == ""
        assert reply["error"]
        assert reply["message_id"] == finished["message_id"]
    assert _in_db(lambda factory: _status(factory, turn_id)) == "failed"
