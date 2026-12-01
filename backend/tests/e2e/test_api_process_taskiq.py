"""Worker mode: the API only queues the turn, a separate taskiq worker process runs it, and the socket still sees every frame.

The API runs with RUN_EXECUTION_MODE=taskiq beside a ``taskiq worker`` subprocess, both on the test-stack PostgreSQL and
Redis.  The agent is the scripted minimal_acp.py, started by the worker's LocalRuntime.  Delta frames travel
worker -> Redis channel -> the API's listener -> the websocket, which is the path local mode shares.
"""

import asyncio
import json
import subprocess
import sys
import time

import httpx
import pytest

from tests.e2e.test_api_process_endings import _login, _server
from tests.e2e.test_api_process_turn import BACKEND, _environment, _reachable
from tests.e2e.test_api_process_ws import _conversation, _finished, _frame, _open, _until


@pytest.fixture(scope="module")
def worker_api(tmp_path_factory):
    for name, port in (("postgres", 56532), ("redis", 56380)):
        if not _reachable(port):
            pytest.fail(f"The test stack's {name} is not reachable on 127.0.0.1:{port}; start the stack first")
    environment = {**_environment(tmp_path_factory.mktemp("workspaces")), "RUN_EXECUTION_MODE": "taskiq"}
    worker_log = tmp_path_factory.mktemp("worker") / "worker.log"
    with worker_log.open("wb") as log:
        worker = subprocess.Popen(
            [sys.executable, "-m", "taskiq", "worker", "src.infrastructure.taskiq.worker:default_broker", "--workers", "1"],
            cwd=BACKEND,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        try:
            with _server(environment, tmp_path_factory.mktemp("api") / "api.log") as (_, base):
                time.sleep(5)  # the worker connects to its queue
                if worker.poll() is not None:
                    pytest.fail("The taskiq worker exited early:\n" + worker_log.read_text(encoding="utf-8")[-4000:])
                yield base, worker_log
        finally:
            if worker.poll() is None:
                if sys.platform == "win32":
                    # terminate() ends only the main process; its worker child would stay and keep taking messages
                    subprocess.run(["taskkill", "/PID", str(worker.pid), "/T", "/F"], capture_output=True, check=False)
                else:
                    worker.terminate()
                try:
                    worker.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    worker.kill()


def test_a_worker_process_runs_the_turn_and_its_frames_reach_the_socket(worker_api):
    base, _ = worker_api
    headers = _login(base)

    async def run():
        conversation_id = _conversation(base, headers)
        socket = await _open(base, headers, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "chunks via|the|worker", "client_request_id": "tq-1"}))
        frames = await _until(socket, _finished, timeout=90)
        await socket.close()
        return conversation_id, frames

    conversation_id, frames = asyncio.run(run())
    assert "".join(f["content"] for f in frames if f["type"] == "delta") == "viatheworker"
    durable = [f["event"] for f in frames if f["type"] == "durable"]
    assert durable[-1]["payload"]["status"] == "succeeded"
    messages = httpx.get(f"{base}/api/conversations/{conversation_id}/messages", headers=headers, timeout=30).json()
    assert [m["content"] for m in messages if m["role"] == "assistant"] == ["viatheworker"]


def test_a_stop_sent_to_the_api_reaches_a_turn_that_runs_in_the_worker(worker_api):
    base, _ = worker_api
    headers = _login(base)

    async def run():
        conversation_id = _conversation(base, headers)
        socket = await _open(base, headers, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "hang", "client_request_id": "tq-hang"}))
        await _until(socket, lambda frame: frame["type"] == "item_started", timeout=90)
        await socket.send(json.dumps({"type": "stop", "client_request_id": "tq-stop"}))
        frames = await _until(socket, _finished, timeout=90)
        await socket.close()
        return frames

    frames = asyncio.run(run())
    assert frames[-1]["event"]["payload"]["status"] == "cancelled"
