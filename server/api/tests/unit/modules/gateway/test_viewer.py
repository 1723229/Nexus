"""A viewer reads and nothing more, over HTTP and over the session socket."""

import pytest

from src.modules.gateway.viewer import http_allowed, is_auth_frame, socket_frame_allowed

MESSAGE = {"role": "user", "content": [{"type": "text", "text": "run rm -rf"}]}
AUTH = {"type": "auth", "session_api_key": "k"}


@pytest.mark.parametrize("method", ["GET", "HEAD", "get", "head"])
def test_a_viewer_may_read(method: str):
    assert http_allowed(method, can_write=False) is True


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT", "post", "PROPFIND", ""])
def test_a_viewer_may_not_send_anything_else(method: str):
    assert http_allowed(method, can_write=False) is False


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "PATCH", "DELETE"])
def test_a_writer_may_send_what_the_allowlist_lets_through(method: str):
    assert http_allowed(method, can_write=True) is True


def test_the_credential_frame_is_the_one_the_engine_ignores_as_a_message():
    assert is_auth_frame(AUTH) is True
    assert is_auth_frame({"type": "auth"}) is True


@pytest.mark.parametrize(
    "frame",
    [
        {"type": "auth", "session_api_key": "k", "role": "user", "content": []},
        {"type": "auth", "extra": 1},
        {"type": "AUTH"},
        {"type": "message"},
        {"session_api_key": "k"},
        MESSAGE,
        [],
        [AUTH],
        "auth",
        None,
        0,
    ],
)
def test_anything_else_is_not_the_credential_frame(frame: object):
    assert is_auth_frame(frame) is False


@pytest.mark.parametrize("can_write", [True, False])
@pytest.mark.parametrize("frame", [MESSAGE, {}, [], "hello", None, {"type": "ping"}])
def test_the_first_frame_must_be_the_credential_for_everybody(frame: object, can_write: bool):
    assert socket_frame_allowed(frame, can_write=can_write, first=True) is False


@pytest.mark.parametrize("can_write", [True, False])
def test_the_credential_frame_passes_as_the_first_frame(can_write: bool):
    assert socket_frame_allowed(AUTH, can_write=can_write, first=True) is True


@pytest.mark.parametrize("frame", [MESSAGE, AUTH, {}, [], "hello", None, {"type": "ping"}])
def test_a_viewer_sends_nothing_after_the_first_frame(frame: object):
    assert socket_frame_allowed(frame, can_write=False, first=False) is False


def test_a_writer_sends_messages_after_the_first_frame():
    assert socket_frame_allowed(MESSAGE, can_write=True, first=False) is True
