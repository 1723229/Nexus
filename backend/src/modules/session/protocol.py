"""The frames of the session websocket.

Server frames are plain dicts, each encoded as one JSON text.  A client ignores a frame type it does not know, so a frame
may gain fields and the protocol may gain types without breaking an older client.  ``sync`` comes first and says where the
history ends; ``durable`` frames are stored events and carry their ``seq``; the rest are transient and never stored.

Client frames are checked here and nowhere else.  A frame that is not JSON, has no known ``type`` or fails its fields is a
ProtocolError, which the caller answers with an ``error`` frame without closing the socket.
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from ...infrastructure.acp.stream import Delta, Emission, ItemAborted, ItemStarted
from .models import SessionEvent

MAX_FRAME_BYTES = 4 * 1024 * 1024  # provisional: to be set from measured traffic
MAX_COMMAND_BYTES = 256 * 1024


class ProtocolError(ValueError):
    """A client frame that cannot be accepted; ``code`` is what the error frame says."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def event_dict(row: SessionEvent) -> dict[str, Any]:
    """One stored event as a client sees it, over REST and over the socket alike."""
    try:
        payload = json.loads(row.payload_json)
    except ValueError:
        payload = None  # one damaged row costs its own payload, never the page
    return {
        "seq": row.seq,
        "event_id": row.event_id,
        "event_type": row.event_type,
        "turn_id": row.turn_id,
        "attempt_number": row.attempt_number,
        "item_id": row.item_id,
        "item_kind": row.item_kind,
        "schema_version": row.schema_version,
        "payload": payload,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def sync_frame(last_seq: int, replay_from: int | None) -> dict[str, Any]:
    """Where the history ends now, and the seq the replay that follows starts after (None: no replay)."""
    return {"type": "sync", "last_seq": last_seq, "replay_from": replay_from}


def durable_frame(row: SessionEvent) -> dict[str, Any]:
    return {"type": "durable", "event": event_dict(row)}


def transient_frame(emission: Emission) -> dict[str, Any] | None:
    """The frame for a transient emission; None for a durable one, which travels as a stored event."""
    if isinstance(emission, ItemStarted):
        return {"type": "item_started", "item_id": emission.item_id, "kind": emission.kind, "attempt": emission.attempt}
    if isinstance(emission, Delta):
        return {
            "type": "delta",
            "item_id": emission.item_id,
            "kind": emission.kind,
            "attempt": emission.attempt,
            "order": emission.order,
            "content": emission.content,
        }
    if isinstance(emission, ItemAborted):
        return {"type": "item_aborted", "item_id": emission.item_id, "attempt": emission.attempt, "reason": emission.reason}
    return None


def error_frame(code: str, message: str, client_request_id: str | None = None) -> dict[str, Any]:
    return {"type": "error", "code": code, "message": message, "client_request_id": client_request_id}


def encode(frame: dict[str, Any]) -> str:
    return json.dumps(frame, ensure_ascii=False, separators=(",", ":"), default=str)


class AuthFrame(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: Literal["auth"]
    token: Annotated[str, Field(min_length=1, max_length=8192)]


class _Command(BaseModel):
    model_config = ConfigDict(extra="ignore")
    client_request_id: Annotated[str, Field(min_length=1, max_length=120)]


class Prompt(_Command):
    type: Literal["prompt"]
    text: Annotated[str, Field(min_length=1, max_length=100_000)]
    # The id the client already shows the message under, so what is shown and what is stored are one message.
    message_id: Annotated[str | None, Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")] = None
    parent_message_id: Annotated[str | None, Field(max_length=64)] = None
    model: Annotated[str | None, Field(max_length=160)] = None
    reasoning_effort: Annotated[str | None, Field(max_length=40)] = None


class Stop(_Command):
    type: Literal["stop"]


class Retry(_Command):
    type: Literal["retry"]
    turn_id: Annotated[int, Field(ge=1)]


class SetModel(_Command):
    type: Literal["set_model"]
    value: Annotated[str, Field(min_length=1, max_length=160)]


class SetReasoningEffort(_Command):
    type: Literal["set_reasoning_effort"]
    value: Annotated[str, Field(max_length=40)]  # the empty string is the agent's own default


class PermissionResponse(_Command):
    type: Literal["permission_response"]
    request_id: Annotated[str, Field(min_length=1, max_length=200)]
    option_id: Annotated[str, Field(min_length=1, max_length=200)]


Command = Prompt | Stop | Retry | SetModel | SetReasoningEffort | PermissionResponse
_COMMANDS: TypeAdapter[Command] = TypeAdapter(Annotated[Command, Field(discriminator="type")])


def _object(raw: str | bytes) -> dict[str, Any]:
    if len(raw) > MAX_COMMAND_BYTES:
        raise ProtocolError("frame_too_large", "The frame is larger than a client may send")
    try:
        value = json.loads(raw)
    except ValueError as error:
        raise ProtocolError("bad_frame", "The frame is not JSON") from error
    if not isinstance(value, dict):
        raise ProtocolError("bad_frame", "The frame is not a JSON object")
    return value


def request_id_of(raw: str | bytes) -> str | None:
    """The client_request_id of a possibly invalid frame, as far as it can be read, so an error can still name its command."""
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return None
    found = value.get("client_request_id") if isinstance(value, dict) else None
    return found if isinstance(found, str) and 0 < len(found) <= 120 else None


def parse_auth(raw: str | bytes) -> str:
    """The token of the first frame; anything else as a first frame is refused."""
    value = _object(raw)
    try:
        return AuthFrame.model_validate(value).token
    except ValidationError as error:
        raise ProtocolError("auth_required", "The first frame must be {type: auth, token}") from error


def parse_command(raw: str | bytes) -> Command:
    value = _object(raw)
    known = {"prompt", "stop", "retry", "set_model", "set_reasoning_effort", "permission_response"}
    if value.get("type") not in known:
        raise ProtocolError("unknown_command", f"Unknown command: {value.get('type')!r}")
    try:
        return _COMMANDS.validate_python(value)
    except ValidationError as error:
        first = error.errors()[0]
        where = ".".join(str(part) for part in first["loc"][1:])
        raise ProtocolError("invalid_command", f"{where}: {first['msg']}") from error
