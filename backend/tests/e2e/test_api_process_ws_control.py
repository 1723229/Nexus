"""Commands over the session websocket against a real API process: stop, permission answers and who may send them.

Same stack as test_api_process_ws.py: a uvicorn subprocess on the test-stack PostgreSQL and Redis, the scripted agent
minimal_acp.py, and the ``websockets`` client.  The accounts are real: they sign up and sign in over HTTP and are added to the
team and the project through the API.
"""

import asyncio
import json
from uuid import uuid4

import httpx

from tests.e2e.test_api_process_turn import PASSWORD
from tests.e2e.test_api_process_ws import _closed_with, _finished, _frame, _open, _until


def _register(base):
    """Sign a new account up and in; its id and its Bearer header."""
    username = "u" + uuid4().hex[:10]
    created = httpx.post(
        base + "/api/users/",
        json={"name": "Ws Tester", "username": username, "email": f"{username}@example.com", "password": PASSWORD},
        timeout=30,
    )
    assert created.status_code == 201, created.text
    login = httpx.post(base + "/api/auth/login", json={"username": username, "password": PASSWORD}, timeout=30)
    assert login.status_code == 200, login.text
    return int(login.json()["user"]["id"]), {"Authorization": "Bearer " + login.json()["token"]}


def _workspace(base, owner):
    """A team, a project and a conversation of the owner; their ids."""
    tag = uuid4().hex[:8]
    team = httpx.post(base + "/api/teams/", json={"name": "team-" + tag}, headers=owner, timeout=30)
    assert team.status_code == 201, team.text
    project = httpx.post(
        base + "/api/projects/", json={"team_id": team.json()["id"], "name": "project-" + tag}, headers=owner, timeout=30
    )
    assert project.status_code == 201, project.text
    conversation = httpx.post(
        base + "/api/convos",
        json={"projectId": project.json()["id"], "title": "control", "endpoint": "dsh"},
        headers=owner,
        timeout=30,
    )
    assert conversation.status_code == 200, conversation.text
    return team.json()["id"], project.json()["id"], int(conversation.json()["conversationId"])


def _invite(base, owner, team_id, project_id, user_id, role):
    added = httpx.post(
        f"{base}/api/teams/{team_id}/members", json={"user_id": user_id, "role": "member"}, headers=owner, timeout=30
    )
    assert added.status_code == 201, added.text
    joined = httpx.post(
        f"{base}/api/projects/{project_id}/members", json={"user_id": user_id, "role": role}, headers=owner, timeout=30
    )
    assert joined.status_code == 201, joined.text


def _durable_of(type_name):
    return lambda frame: frame.get("type") == "durable" and frame["event"]["event_type"] == type_name


def test_stop_over_the_socket_cancels_a_running_turn_and_the_socket_sees_it_end(api, headers):
    async def run():
        _, _, conversation_id = _workspace(api, headers)
        socket = await _open(api, headers, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "hang", "client_request_id": "stop-prompt"}))
        await _until(socket, lambda frame: frame["type"] == "item_started")  # the agent is running and waiting
        await socket.send(json.dumps({"type": "stop", "client_request_id": "stop-1"}))
        frames = await _until(socket, _finished)
        await socket.close()
        return frames

    frames = asyncio.run(run())
    ack = next(frame for frame in frames if frame["type"] == "ack" and frame["client_request_id"] == "stop-1")
    assert ack["turn_id"]
    assert frames[-1]["event"]["payload"]["status"] == "cancelled"


def test_a_permission_answer_over_the_socket_lets_the_waiting_turn_go_on(api, headers):
    async def run():
        _, _, conversation_id = _workspace(api, headers)
        socket = await _open(api, headers, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "permission", "client_request_id": "perm-prompt"}))
        asked = (await _until(socket, _durable_of("permission_requested")))[-1]["event"]["payload"]
        offered = {option["option_id"] for option in asked["options"]}
        assert "allow-once" in offered
        await socket.send(
            json.dumps(
                {
                    "type": "permission_response",
                    "request_id": asked["request_id"],
                    "option_id": "allow-once",
                    "client_request_id": "perm-1",
                }
            )
        )
        frames = await _until(socket, _finished)
        await socket.close()
        return frames

    frames = asyncio.run(run())
    durable = [frame["event"] for frame in frames if frame["type"] == "durable"]
    resolved = next(event for event in durable if event["event_type"] == "permission_resolved")
    assert resolved["payload"]["outcome"] == "selected" and resolved["payload"]["option_id"] == "allow-once"
    assert resolved["payload"]["reason"] == "person"
    text = next(event for event in durable if event["event_type"] == "assistant_text")
    assert "selected:allow-once" in text["payload"]["text"]
    assert durable[-1]["payload"]["status"] == "succeeded"


def test_an_option_the_agent_never_offered_selects_nothing(api, headers):
    async def run():
        _, _, conversation_id = _workspace(api, headers)
        socket = await _open(api, headers, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "permission", "client_request_id": "forge-prompt"}))
        asked = (await _until(socket, _durable_of("permission_requested")))[-1]["event"]["payload"]
        forged = {
            "type": "permission_response",
            "request_id": asked["request_id"],
            "option_id": "allow-forever-and-ever",
            "client_request_id": "forge-1",
        }
        await socket.send(json.dumps(forged))
        await _until(socket, lambda frame: frame["type"] == "ack" and frame["client_request_id"] == "forge-1")
        await asyncio.sleep(3)  # the gate reads decisions every second and must have ignored this one
        await socket.send(json.dumps({"type": "stop", "client_request_id": "forge-stop"}))
        frames = await _until(socket, _finished)
        await socket.close()
        return frames

    durable = [frame["event"] for frame in asyncio.run(run()) if frame["type"] == "durable"]
    resolved = next(event for event in durable if event["event_type"] == "permission_resolved")
    assert resolved["payload"]["outcome"] == "cancelled"
    assert resolved["payload"]["option_id"] is None
    assert durable[-1]["payload"]["status"] == "cancelled"


def test_a_viewer_follows_a_conversation_but_every_command_is_refused(api, headers):
    async def run():
        team_id, project_id, conversation_id = _workspace(api, headers)
        viewer_id, viewer = _register(api)
        _invite(api, headers, team_id, project_id, viewer_id, "viewer")
        socket = await _open(api, viewer, conversation_id)
        sync = await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "chunks nope", "client_request_id": "viewer-1"}))
        refusal = (await _until(socket, lambda frame: frame["type"] in ("ack", "error")))[-1]
        await socket.close()
        history = httpx.get(
            f"{api}/api/conversations/{conversation_id}/events", params={"limit": 100}, headers=headers, timeout=30
        ).json()
        return sync, refusal, history

    sync, refusal, history = asyncio.run(run())
    assert sync["type"] == "sync"
    assert refusal["type"] == "error" and refusal["client_request_id"] == "viewer-1"
    assert history["events"] == [], "the refused prompt started nothing"


def test_an_account_outside_the_project_is_refused_with_4004(api, headers):
    async def run():
        _, _, conversation_id = _workspace(api, headers)
        _, stranger = _register(api)
        socket = await _open(api, stranger, conversation_id)
        return await _closed_with(socket)

    assert asyncio.run(run()) == 4004


def test_a_project_editor_may_send_commands(api, headers):
    async def run():
        team_id, project_id, conversation_id = _workspace(api, headers)
        editor_id, editor = _register(api)
        _invite(api, headers, team_id, project_id, editor_id, "editor")
        socket = await _open(api, editor, conversation_id)
        await _frame(socket)
        await socket.send(json.dumps({"type": "prompt", "text": "chunks edited", "client_request_id": "editor-1"}))
        frames = await _until(socket, _finished)
        await socket.close()
        return frames

    frames = asyncio.run(run())
    assert any(frame["type"] == "ack" for frame in frames)
    assert frames[-1]["event"]["payload"]["status"] == "succeeded"
