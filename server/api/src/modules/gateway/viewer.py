"""What a read-only member may send, over HTTP and over the session socket.

A viewer reads. Over HTTP that means the safe methods; over the socket it means nothing at all
once the first frame, which only presents the credential, is through: the engine takes any other
inbound frame for a message to run. Everything not named here is refused.
"""

from typing import Any

from .allowlist import READ_METHODS

AUTH_FRAME_KEYS = frozenset({"type", "session_api_key"})


def http_allowed(method: str, can_write: bool) -> bool:
    """Whether the caller may send this method: a reader only the read methods."""
    return can_write or method.upper() in READ_METHODS


def is_auth_frame(frame: Any) -> bool:
    """Whether the frame is the one the engine reads as a credential and ignores as a message."""
    return isinstance(frame, dict) and frame.get("type") == "auth" and set(frame) <= AUTH_FRAME_KEYS


def socket_frame_allowed(frame: Any, can_write: bool, first: bool) -> bool:
    """Whether an inbound socket frame may reach the engine.

    The first frame must be the credential, for everybody. Later on a writer may send what the
    engine takes as a message, and a reader nothing.
    """
    if first:
        return is_auth_frame(frame)

    return can_write
