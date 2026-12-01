"""The session websocket against a real API process: sign-in by first frame, history, live frames and commands.

The API is a uvicorn subprocess on the test-stack PostgreSQL and Redis, the agent is the scripted minimal_acp.py, and the
client is the ``websockets`` library over a real socket.  Delta frames travel agent -> Redis -> listener -> socket.
"""

import asyncio
import json
import time
from uuid import uuid4

import httpx
import websockets
from websockets.exceptions import ConnectionClosed

WAIT = 60.0


def _ws_url(base, conversation_id, query=""):
    return base.replace("http", "ws", 1) + f"/api/conversations/{conversation_id}/session{query}"


def _conversation(api, headers):
    created = httpx.post(api + "/api/convos", json={"title": "ws", "endpoint": "dsh"}, headers=headers, timeout=30)
    assert created.status_code == 200, created.text
    return int(created.json()["conversationId"])


async def _open(api, headers, conversation_id, query=""):
    socket = await websockets.connect(_ws_url(api, conversation_id, query))
    token = headers["Authorization"].removeprefix("Bearer ")
    await socket.send(json.dumps({"type": "auth", "token": token}))
    return socket


async def _frame(socket, timeout=WAIT):
    return json.loads(await asyncio.wait_for(socket.recv(), timeout))


async def _until(socket, predicate, timeout=WAIT):
    seen = []
    deadline = time.monotonic() + timeout
    while True:
        frame = await _frame(socket, max(0.1, deadline - time.monotonic()))
        seen.append(frame)
        if predicate(frame):
            return seen


async def _closed_with(socket):
    try:
        await asyncio.wait_for(socket.recv(), 20)
    except ConnectionClosed as closed:
        return closed.rcvd.code
    raise AssertionError("the socket stayed open")


def _finished(frame):
    return frame.get("type") == "durable" and frame["event"]["event_type"] == "turn_finished"


def test_a_wrong_token_closes_the_socket_with_4401(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        socket = await websockets.connect(_ws_url(api, conversation_id))
        await socket.send(json.dumps({"type": "auth", "token": "not-a-token"}))
        return await _closed_with(socket)

    assert asyncio.run(run()) == 4401


def test_a_first_frame_that_is_not_auth_closes_the_socket_with_4401(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        socket = await websockets.connect(_ws_url(api, conversation_id))
        await socket.send(json.dumps({"type": "prompt", "text": "hi", "client_request_id": "x"}))
        return await _closed_with(socket)

    assert asyncio.run(run()) == 4401


def test_a_conversation_that_does_not_exist_closes_the_socket_with_4004(api, headers):
    async def run():
        socket = await _open(api, headers, 2_000_000_000)
        return await _closed_with(socket)

    assert asyncio.run(run()) == 4004


def test_a_prompt_over_the_socket_streams_deltas_then_the_durable_end(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        socket = await _open(api, headers, conversation_id)
        first = await _frame(socket)
        assert first["type"] == "sync" and first["replay_from"] is None
        await socket.send(json.dumps({"type": "prompt", "text": "chunks one|two|three", "client_request_id": "ws-prompt-1"}))
        frames = await _until(socket, _finished)
        await socket.close()
        return frames

    frames = asyncio.run(run())
    kinds = [frame["type"] for frame in frames]
    assert "ack" in kinds
    ack = next(frame for frame in frames if frame["type"] == "ack")
    assert ack["client_request_id"] == "ws-prompt-1" and ack["turn_id"]
    deltas = [frame["content"] for frame in frames if frame["type"] == "delta"]
    assert "".join(deltas) == "onetwothree"
    assert kinds.index("item_started") < kinds.index("delta")
    durable = [frame["event"] for frame in frames if frame["type"] == "durable"]
    started = next(event for event in durable if event["event_type"] == "turn_started")
    assert started["payload"]["input_message_id"], "the client finds the reply it is building by the message it answers"
    assert durable[-1]["payload"]["message_id"] == started["payload"]["input_message_id"] + "_"
    seqs = [event["seq"] for event in durable]
    assert seqs == sorted(set(seqs)), "durable frames arrive once and in order"
    text = next(event for event in durable if event["event_type"] == "assistant_text")
    assert text["payload"]["text"] == "onetwothree"
    assert durable[-1]["payload"]["status"] == "succeeded"


def test_a_message_id_the_client_chose_is_acknowledged_stored_and_the_base_of_the_reply_id(api, headers):
    chosen = "client-" + uuid4().hex[:16]  # message ids are unique across the database, which outlives a test run

    async def run():
        conversation_id = _conversation(api, headers)
        socket = await _open(api, headers, conversation_id)
        await _frame(socket)
        command = {"type": "prompt", "text": "chunks mine", "message_id": chosen, "client_request_id": "ws-id"}
        await socket.send(json.dumps(command))
        frames = await _until(socket, _finished)
        await socket.close()
        return conversation_id, frames

    conversation_id, frames = asyncio.run(run())
    ack = next(frame for frame in frames if frame["type"] == "ack")
    assert ack["message_id"] == chosen
    durable = [frame["event"] for frame in frames if frame["type"] == "durable"]
    started = next(event for event in durable if event["event_type"] == "turn_started")
    assert started["payload"]["input_message_id"] == chosen
    assert durable[-1]["payload"]["message_id"] == chosen + "_"
    messages = httpx.get(f"{api}/api/conversations/{conversation_id}/messages", headers=headers, timeout=30).json()
    assert {message["message_id"] for message in messages} == {chosen, chosen + "_"}


def test_a_message_id_that_is_not_acceptable_answers_with_an_error_and_starts_nothing(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        socket = await _open(api, headers, conversation_id)
        await _frame(socket)
        command = {"type": "prompt", "text": "chunks no", "message_id": "bad id!", "client_request_id": "ws-bad"}
        await socket.send(json.dumps(command))
        refusal = (await _until(socket, lambda frame: frame["type"] in ("ack", "error")))[-1]
        await socket.close()
        return conversation_id, refusal

    conversation_id, refusal = asyncio.run(run())
    assert refusal["type"] == "error" and refusal["client_request_id"] == "ws-bad"
    history = httpx.get(f"{api}/api/conversations/{conversation_id}/events", params={"limit": 50}, headers=headers, timeout=30)
    assert history.json()["events"] == []


def test_a_repeated_client_request_id_is_acknowledged_with_the_same_turn(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        socket = await _open(api, headers, conversation_id)
        command = {"type": "prompt", "text": "chunks again", "client_request_id": "ws-dup"}
        await socket.send(json.dumps(command))
        first = (await _until(socket, lambda f: f["type"] == "ack"))[-1]
        await _until(socket, _finished)
        await socket.send(json.dumps(command))
        second = (await _until(socket, lambda f: f["type"] in ("ack", "error")))[-1]
        await socket.close()
        return first, second

    first, second = asyncio.run(run())
    assert second["type"] == "ack" and second["turn_id"] == first["turn_id"]


def test_an_unknown_command_answers_with_an_error_frame_and_keeps_the_socket_open(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        socket = await _open(api, headers, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "dance", "client_request_id": "u1"}))
        error = (await _until(socket, lambda f: f["type"] == "error"))[-1]
        await socket.send(json.dumps({"type": "stop", "client_request_id": "u2"}))
        ack = (await _until(socket, lambda f: f["type"] == "ack"))[-1]
        await socket.close()
        return error, ack

    error, ack = asyncio.run(run())
    assert error["code"] == "unknown_command"
    assert ack["client_request_id"] == "u2"


def test_a_new_connection_replays_history_after_the_seq_it_names_without_repeats(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        live = await _open(api, headers, conversation_id)
        await live.send(json.dumps({"type": "prompt", "text": "chunks history", "client_request_id": "ws-hist"}))
        frames = await _until(live, _finished)
        await live.close()
        seqs = [f["event"]["seq"] for f in frames if f["type"] == "durable"]
        cut = seqs[0]
        replay = await _open(api, headers, conversation_id, f"?after_seq={cut}")
        sync = await _frame(replay)
        got = []
        while len(got) < len(seqs) - 1:
            frame = await _frame(replay)
            if frame["type"] == "durable":
                got.append(frame["event"]["seq"])
        whole = await _open(api, headers, conversation_id, "?after_seq=-1")
        whole_sync = await _frame(whole)
        first_whole = (await _until(whole, lambda f: f["type"] == "durable"))[-1]
        await replay.close()
        await whole.close()
        return seqs, cut, sync, got, whole_sync, first_whole

    seqs, cut, sync, got, whole_sync, first_whole = asyncio.run(run())
    assert sync["type"] == "sync" and sync["replay_from"] == cut and sync["last_seq"] == seqs[-1]
    assert got == seqs[1:]
    assert whole_sync["replay_from"] == 0
    assert first_whole["event"]["seq"] == 1


def test_two_sockets_on_one_conversation_both_see_the_whole_turn(api, headers):
    async def run():
        conversation_id = _conversation(api, headers)
        one = await _open(api, headers, conversation_id)
        two = await _open(api, headers, conversation_id)
        await _frame(one)
        await _frame(two)
        await one.send(json.dumps({"type": "prompt", "text": "chunks both", "client_request_id": "ws-two"}))
        first, second = await asyncio.gather(_until(one, _finished), _until(two, _finished))
        await one.close()
        await two.close()
        return first, second

    first, second = asyncio.run(run())
    pick = lambda frames: [f["event"]["seq"] for f in frames if f["type"] == "durable"]  # noqa: E731
    assert pick(first) == pick(second)
    assert "".join(f["content"] for f in second if f["type"] == "delta") == "both"
