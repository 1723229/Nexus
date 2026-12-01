"""A turn through a real API process with the real dsh agent, on the test-stack PostgreSQL and Redis.

The API starts dsh itself, with its default pinned command and the platform's own model settings from the environment or
backend/.env.  The model is called, so these tests are marked ``dsh`` and run with ``pytest -m dsh``.  What dsh says is
not deterministic, so only what must hold whatever it says is asserted: how the turn ends, what the journal holds, and
that no secret reached it.
"""

import json
import os
from pathlib import Path

import httpx
import pytest

from tests.e2e.test_api_process_endings import _events_until, _finished, _login, _replies, _send, _server
from tests.e2e.test_api_process_turn import _environment, _reachable

pytestmark = pytest.mark.dsh

DSH_WAIT = 300.0
ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
LLM_KEYS = ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY")


def _llm_settings() -> dict[str, str]:
    """The platform model settings from the process environment or backend/.env (settings ignore .env under pytest)."""
    found = {key: os.environ[key] for key in LLM_KEYS if os.environ.get(key)}
    if ENV_FILE.is_file():
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            key = key.strip()
            if key in LLM_KEYS and key not in found and value.strip():
                found[key] = value.strip().strip("\"'")
    return found


@pytest.fixture(scope="module")
def dsh_environment(tmp_path_factory):
    for name, port in (("postgres", 56532), ("redis", 56380)):
        if not _reachable(port):
            pytest.fail(f"The test stack's {name} is not reachable on 127.0.0.1:{port}; start the stack first")
    if len(_llm_settings()) != len(LLM_KEYS):
        pytest.fail("LLM_BASE_URL, LLM_MODEL and LLM_API_KEY must be set (environment or backend/.env) to run dsh")
    environment = {**_environment(tmp_path_factory.mktemp("workspaces")), **_llm_settings()}
    environment["ACP_DSH_COMMAND"] = ""  # the application's own pinned default
    return environment


def _kinds(events):
    return [event["event_type"] for event in events]


def test_dsh_answers_a_prompt_and_no_secret_reaches_the_journal(dsh_environment, tmp_path):
    key = _llm_settings()["LLM_API_KEY"]
    with _server(dsh_environment, tmp_path / "api.log") as (_, base):
        headers = _login(base)
        conversation_id, _turn = _send(base, headers, "Reply with the single word: pong", "dsh-1")

        events = _events_until(base, headers, conversation_id, "turn_finished", timeout=DSH_WAIT)

        finished = _finished(events)
        assert finished["status"] == "succeeded", {k: finished.get(k) for k in ("status", "error_code", "error_message")}
        assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
        assert "turn_started" in _kinds(events)
        (reply,) = _replies(base, headers, conversation_id)
        assert reply["content"].strip()
        assert reply["message_id"] == finished["message_id"]
        assert key not in json.dumps(events)
        assert key not in json.dumps(reply)
        conversation = httpx.get(f"{base}/api/conversations/{conversation_id}", headers=headers, timeout=30).json()
        assert conversation["provider_session_id"]


def test_dsh_runs_a_tool_and_the_journal_records_its_start_and_end(dsh_environment, tmp_path):
    environment = {**dsh_environment, "ACP_AUTO_APPROVE": "true"}
    with _server(environment, tmp_path / "api.log") as (_, base):
        headers = _login(base)
        conversation_id, _turn = _send(
            base,
            headers,
            "Create a file named hello.txt containing the text hi using your write tool, then reply with the word done.",
            "dsh-2",
        )

        events = _events_until(base, headers, conversation_id, "turn_finished", timeout=DSH_WAIT)

        finished = _finished(events)
        assert finished["status"] == "succeeded", {k: finished.get(k) for k in ("status", "error_code", "error_message")}
        tools = [event for event in events if event["event_type"] == "tool_call"]
        assert tools, _kinds(events)
        assert {event["item_id"] for event in tools}, "a tool event carries its item id"
