"""What the bridge lets through and how it addresses the engine."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from src.modules.gateway.bridge import INTERNAL_ERROR, admit, bridge, socket_url
from src.modules.gateway.bridge import sendable as close_code_for

MESSAGE = json.dumps({"role": "user", "content": [{"type": "text", "text": "hi"}]})
AUTH = json.dumps({"type": "auth", "session_api_key": "forged"})
CONVERSATION = "0e851eab6fe34f898d5a8a695b788bcd"


def test_a_writer_sends_messages_and_a_reader_sends_nothing():
    assert admit(MESSAGE, can_write=True) is True
    assert admit(MESSAGE, can_write=False) is False


@pytest.mark.parametrize("can_write", [True, False])
def test_the_callers_own_credential_frame_never_reaches_the_engine(can_write: bool):
    assert admit(AUTH, can_write=can_write) is False
    assert admit(json.dumps({"type": "auth"}), can_write=can_write) is False


def test_an_auth_frame_with_extra_keys_is_a_message_to_the_engine_so_only_a_writer_sends_it():
    padded = json.dumps({"type": "auth", "session_api_key": "k", "role": "user"})

    assert admit(padded, can_write=True) is True
    assert admit(padded, can_write=False) is False


@pytest.mark.parametrize("text", ["not json", "", "{", "[1, 2"])
def test_text_that_is_not_json_passes_for_a_writer_only(text: str):
    assert admit(text, can_write=True) is True
    assert admit(text, can_write=False) is False


def test_the_engine_socket_is_addressed_by_conversation_and_never_by_the_callers_query():
    assert socket_url("http://127.0.0.1:41000", CONVERSATION, None) == f"ws://127.0.0.1:41000/sockets/session/{CONVERSATION}"
    assert socket_url("http://127.0.0.1:41000/", CONVERSATION, 7) == (
        f"ws://127.0.0.1:41000/sockets/session/{CONVERSATION}?after_seq=7"
    )
    assert socket_url("https://sandbox.internal:9000", CONVERSATION, -1).startswith("wss://sandbox.internal:9000/")
    assert "session_api_key" not in socket_url("http://127.0.0.1:41000", CONVERSATION, 7)


@pytest.mark.parametrize("code", [1000, 1001, 1008, 1009, 1011, 1013, 3000, 4001, 4004, 4999])
def test_a_close_code_a_frame_may_carry_is_handed_on(code: int):
    assert close_code_for(code) == code


@pytest.mark.parametrize("code", [None, 0, 999, 1005, 1006, 1015, 2999, 5000, 65535])
def test_a_code_that_may_not_appear_in_a_close_frame_becomes_an_internal_error(code: int | None):
    assert close_code_for(code) == INTERNAL_ERROR


@pytest.mark.parametrize("sender", ["engine", "caller"])
async def test_shared_socket_checks_access_before_forwarding_each_direction(monkeypatch, sender):
    caller = AsyncMock()
    engine = AsyncMock()
    waiting = asyncio.Event()

    async def engine_frames():
        if sender == "engine":
            yield "progress"
        await waiting.wait()

    async def caller_frame():
        if sender == "caller":
            return {"type": "websocket.receive", "text": MESSAGE}
        await waiting.wait()

    engine.__aiter__.side_effect = engine_frames
    caller.receive.side_effect = caller_frame
    monkeypatch.setattr("src.modules.gateway.bridge.connect", AsyncMock(return_value=engine))
    async with asyncio.timeout(1):
        result = await bridge(
            caller, "http://engine", CONVERSATION, "key", True, still_authorized=AsyncMock(return_value=False)
        )
    assert result.forwarded == 0
    assert [json.loads(call.args[0])["type"] for call in engine.send.await_args_list] == ["auth"]
    caller.send_text.assert_not_awaited()
    caller.close.assert_awaited_once_with(code=1008, reason="access_changed")
