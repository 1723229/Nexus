"""Time limits of the session websocket against a real API process: the first frame, and an account that goes away.

The API runs with the two intervals shortened through the environment (the defaults are 10 seconds for the first frame and
5 minutes between looks at the account), so the tests wait seconds and not minutes.
"""

import asyncio
import json
import time

import pytest
import websockets
from sqlalchemy import update

from src.modules.user.models import User
from tests.e2e.test_api_process_endings import _in_db, _server
from tests.e2e.test_api_process_turn import _environment, _reachable
from tests.e2e.test_api_process_ws import _closed_with, _frame, _open, _ws_url
from tests.e2e.test_api_process_ws_control import _register, _workspace


@pytest.fixture(scope="module")
def quick_api(tmp_path_factory):
    for name, port in (("postgres", 56532), ("redis", 56380)):
        if not _reachable(port):
            pytest.fail(f"The test stack's {name} is not reachable on 127.0.0.1:{port}; start the stack first")
    environment = {
        **_environment(tmp_path_factory.mktemp("workspaces")),
        "SESSION_WS_AUTH_SECONDS": "2",
        "SESSION_WS_RECHECK_SECONDS": "3",
    }
    with _server(environment, tmp_path_factory.mktemp("api") / "api.log") as (_, base):
        yield base


async def _delete_account(factory, user_id):
    async with factory() as db:
        await db.execute(update(User).where(User.id == user_id).values(is_deleted=True))
        await db.commit()


def test_a_socket_that_sends_no_first_frame_is_closed_with_4401(quick_api):
    async def run():
        socket = await websockets.connect(_ws_url(quick_api, 1))
        started = time.monotonic()
        code = await _closed_with(socket)
        return code, time.monotonic() - started

    code, waited = asyncio.run(run())
    assert code == 4401
    assert 1.5 <= waited < 15, "it is closed when the first-frame window ends, not before and not never"


def test_a_socket_is_closed_once_its_account_is_gone(quick_api):
    user_id, headers = _register(quick_api)
    _, _, conversation_id = _workspace(quick_api, headers)

    async def run():
        socket = await _open(quick_api, headers, conversation_id)
        first = await _frame(socket)
        await asyncio.to_thread(_in_db, lambda factory: _delete_account(factory, user_id))  # _in_db runs its own loop
        code = await _closed_with(socket)
        return first, code

    first, code = asyncio.run(run())
    assert first["type"] == "sync"
    assert code == 4401


def test_a_socket_of_an_account_that_stays_is_still_open_after_the_check(quick_api):
    user_id, headers = _register(quick_api)
    _, _, conversation_id = _workspace(quick_api, headers)

    async def run():
        socket = await _open(quick_api, headers, conversation_id)
        await _frame(socket)
        await asyncio.sleep(7)  # two looks at the account
        await socket.send(json.dumps({"type": "stop", "client_request_id": "still-here"}))
        answer = await _frame(socket)
        await socket.close()
        return answer

    answer = asyncio.run(run())
    assert answer["type"] == "ack" and answer["client_request_id"] == "still-here"
