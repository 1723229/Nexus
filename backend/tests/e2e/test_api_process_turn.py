"""A turn through a real API process: HTTP in, the scripted ACP agent as a child process, the journal read back over HTTP.

The API is a uvicorn subprocess on the test-stack PostgreSQL and Redis (start them with
``docker compose -f backend/tests/stack/docker-compose.yml up -d --wait postgres redis``).  The agent is
tests/fixtures/minimal_acp.py, started by the application's own LocalRuntime exactly as dsh would be.  Nothing in the
process is replaced: the login, the queueing, the dispatch, the actor and the journal are the production ones.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

BACKEND = Path(__file__).resolve().parents[2]
AGENT = BACKEND / "tests" / "fixtures" / "minimal_acp.py"
PASSWORD = "E2e-Passw0rd-Strong!9"
WAIT = 90.0


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _reachable(port: int) -> bool:
    with socket.socket() as probe:
        probe.settimeout(2)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _environment(workspaces: Path) -> dict[str, str]:
    forward = lambda path: str(path).replace("\\", "/")  # noqa: E731 - shlex reads a backslash as an escape
    return {
        **os.environ,
        "PYTHONUTF8": "1",
        "ENVIRONMENT": "development",
        "PRODUCTION_SECURITY_VALIDATION_ENABLED": "false",
        "CREATE_TABLES_ON_STARTUP": "true",
        "SESSION_SECURE_COOKIES": "false",
        "POSTGRES_SERVER": "127.0.0.1",
        "POSTGRES_PORT": "56532",
        "POSTGRES_USER": "test",
        "POSTGRES_PASSWORD": "test",
        "POSTGRES_DB": "test",
        "CACHE_REDIS_HOST": "127.0.0.1",
        "CACHE_REDIS_PORT": "56380",
        "SESSION_REDIS_HOST": "127.0.0.1",
        "SESSION_REDIS_PORT": "56380",
        "TASKIQ_REDIS_HOST": "127.0.0.1",
        "TASKIQ_REDIS_PORT": "56380",
        "RUN_EXECUTION_MODE": "local",
        # Pinned: backend/.env may say true, and a process that reads it (the browser tests' server does; one started under
        # pytest does not) would approve every request itself, so no test could see a person decide.
        "ACP_AUTO_APPROVE": "false",
        "ACP_DEFAULT_PROVIDER": "dsh",
        "ACP_ENABLED_PROVIDERS": "dsh",
        "ACP_DSH_COMMAND": f"{forward(sys.executable)} {forward(AGENT)}",
        "RUNNER_WORKSPACE_ROOT": str(workspaces),
        "ADMIN_NAME": "E2E Admin",
        "ADMIN_EMAIL": "e2e-admin@example.com",
        "ADMIN_USERNAME": "e2eadmin",
        "ADMIN_PASSWORD": PASSWORD,
    }


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    """The base URL of a running API process; the process log is printed when it never became ready."""
    for name, port in (("postgres", 56532), ("redis", 56380)):
        if not _reachable(port):
            pytest.fail(f"The test stack's {name} is not reachable on 127.0.0.1:{port}; start the stack first")
    workspaces = tmp_path_factory.mktemp("workspaces")
    log_path = tmp_path_factory.mktemp("api") / "api.log"
    environment = _environment(workspaces)
    port = _free_port()
    with log_path.open("wb") as log:
        server = subprocess.Popen(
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
                if server.poll() is not None:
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
            yield base
        finally:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()


@pytest.fixture(scope="module")
def headers(api):
    answer = httpx.post(api + "/api/auth/login", json={"username": "e2eadmin", "password": PASSWORD}, timeout=30)
    assert answer.status_code == 200, answer.text
    return {"Authorization": "Bearer " + answer.json()["token"]}


def _events_until(api, headers, conversation_id, event_type, timeout=WAIT):
    deadline = time.monotonic() + timeout
    while True:
        page = httpx.get(
            f"{api}/api/conversations/{conversation_id}/events", params={"after_seq": 0, "limit": 500}, headers=headers
        )
        assert page.status_code == 200, page.text
        events = page.json()["events"]
        if any(event["event_type"] == event_type for event in events):
            return events
        assert time.monotonic() < deadline, f"no {event_type} event in time; saw {[e['event_type'] for e in events]}"
        time.sleep(0.3)


def test_a_prompt_over_http_runs_a_turn_and_leaves_its_events_and_reply(api, headers):
    sent = httpx.post(api + "/api/turns", json={"text": "chunks hi", "clientId": "e2e-1"}, headers=headers, timeout=30)
    assert sent.status_code == 201, sent.text
    turn = sent.json()["turn"]
    conversation_id = turn["conversationId"]
    assert turn["status"] == "queued"

    events = _events_until(api, headers, conversation_id, "turn_finished")

    kinds = [event["event_type"] for event in events]
    assert kinds[-1] == "turn_finished"
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    finished = events[-1]["payload"]
    assert finished["status"] == "succeeded", finished
    messages = httpx.get(f"{api}/api/conversations/{conversation_id}/messages", headers=headers).json()
    replies = [message for message in messages if message["role"] == "assistant"]
    assert [reply["content"] for reply in replies] == ["hi"]
    assert replies[0]["message_id"] == finished["message_id"]


def test_the_same_client_id_neither_stores_nor_runs_anything_again(api, headers):
    first = httpx.post(api + "/api/turns", json={"text": "chunks again", "clientId": "e2e-2"}, headers=headers, timeout=30)
    conversation_id = first.json()["turn"]["conversationId"]
    _events_until(api, headers, conversation_id, "turn_finished")
    before = len(
        httpx.get(f"{api}/api/conversations/{conversation_id}/events", params={"limit": 500}, headers=headers).json()["events"]
    )

    again = httpx.post(
        api + "/api/turns",
        json={"text": "chunks again", "clientId": "e2e-2", "conversationId": conversation_id},
        headers=headers,
        timeout=30,
    )

    assert again.status_code == 201, again.text
    assert again.json()["turn"]["id"] == first.json()["turn"]["id"]
    time.sleep(2)
    after = len(
        httpx.get(f"{api}/api/conversations/{conversation_id}/events", params={"limit": 500}, headers=headers).json()["events"]
    )
    assert after == before
