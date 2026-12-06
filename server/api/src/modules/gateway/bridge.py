"""Bridging a caller's session socket to the engine of one conversation.

The caller was authorized before the socket reached this module, so the gateway presents the
conversation's own session key to the engine in the first frame and never forwards a credential
the caller sent. What the caller sends afterwards is admitted frame by frame: an auth frame is
dropped. A write requires a current runtime grant. Idle sockets also revalidate their session.
"""

import asyncio
import contextlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from starlette.websockets import WebSocket, WebSocketDisconnect
from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidHandshake

from .public_events import public_frame
from .viewer import is_auth_frame

MAX_INBOUND_BYTES = 1024 * 1024
"""The largest frame a caller may send; a bigger one ends the socket."""

MAX_ENGINE_FRAME_BYTES = 5 * 1024 * 1024
"""The engine drops its own connection above 4 MiB a frame, so this never cuts one short."""

CONNECT_TIMEOUT_SECONDS = 5.0
ACCESS_CHECK_SECONDS = 10.0

TOO_BIG = 1009
TRY_AGAIN_LATER = 1013
INTERNAL_ERROR = 1011

SENDABLE = frozenset({1000, 1001, 1002, 1003, 1007, 1008, 1009, 1010, 1011, 1012, 1013, 1014})
"""The registered close codes that may appear in a close frame, besides 3000 to 4999."""


@dataclass
class Bridged:
    """What one bridged socket did, for the caller of ``bridge`` and for tests."""

    forwarded: int = 0
    dropped: int = 0


def socket_url(endpoint: str, conversation_id: str, after_seq: int | None) -> str:
    """The engine's session socket for the conversation; the caller's own query never goes along."""
    scheme = "wss" if endpoint.startswith("https://") else "ws"
    host = endpoint.split("://", 1)[-1].rstrip("/")
    query = "" if after_seq is None else f"?after_seq={int(after_seq)}"

    return f"{scheme}://{host}/sockets/session/{conversation_id}{query}"


def admit(text: str, can_write: bool) -> bool:
    """Whether a frame the caller sent may reach the engine.

    The caller's auth frame is dropped for everybody, since the gateway has authenticated them
    already and the engine reads any other frame as a message. Text that is not JSON passes for a
    writer, and the engine answers it with an error frame; a reader gets nothing through.
    """
    try:
        frame = json.loads(text)
    except ValueError:
        return can_write

    if is_auth_frame(frame):
        return False

    return can_write


def sendable(code: int | None) -> int:
    """The close code to hand the caller: the engine's, where a close frame may carry it."""
    if code is not None and (code in SENDABLE or 3000 <= code <= 4999):
        return code

    return INTERNAL_ERROR


async def bridge(
    websocket: WebSocket,
    endpoint: str,
    conversation_id: str,
    session_key: str,
    can_write: bool,
    after_seq: int | None = None,
    *,
    still_authorized: Callable[[], Awaitable[bool]] | None = None,
) -> Bridged:
    """Accept the caller's socket and carry frames both ways until either side ends."""
    outcome = Bridged()
    try:
        upstream = await connect(
            socket_url(endpoint, conversation_id, after_seq),
            open_timeout=CONNECT_TIMEOUT_SECONDS,
            max_size=MAX_ENGINE_FRAME_BYTES,
            compression=None,
            proxy=None,
        )
    except (OSError, TimeoutError, InvalidHandshake):
        await websocket.accept()
        await websocket.close(code=TRY_AGAIN_LATER, reason="sandbox_unavailable")

        return outcome

    async with upstream:
        await upstream.send(json.dumps({"type": "auth", "session_api_key": session_key}))
        await websocket.accept()

        revoked = False

        last_checked = float("-inf")
        clock = asyncio.get_running_loop().time

        async def allowed(*, before_write: bool = False) -> bool:
            nonlocal last_checked, revoked
            if not revoked and still_authorized is not None and (before_write or clock() - last_checked >= 1):
                # A text delta stream can carry hundreds of frames per second. Check reads at
                # most once per second, while every command checks its live grant before dispatch.
                if not await still_authorized():
                    revoked = True
                last_checked = clock()
            return not revoked

        async def check_idle() -> None:
            while True:
                await asyncio.sleep(ACCESS_CHECK_SECONDS)
                if not await allowed():
                    return

        async def to_caller() -> None:
            try:
                async for message in upstream:
                    if not await allowed():
                        return
                    projected = public_frame(message)
                    if projected is not None:
                        await websocket.send_text(projected)
            except (ConnectionClosed, WebSocketDisconnect, RuntimeError):
                return

        async def to_engine() -> None:
            try:
                while True:
                    message = await websocket.receive()
                    if message["type"] == "websocket.disconnect":
                        return

                    text = message.get("text")
                    if text is None:
                        outcome.dropped += 1
                        continue

                    if len(text.encode()) > MAX_INBOUND_BYTES:
                        await websocket.close(code=TOO_BIG, reason="frame_too_large")
                        return

                    if not admit(text, can_write):
                        outcome.dropped += 1
                        continue

                    if not await allowed(before_write=True):
                        return
                    await upstream.send(text)
                    outcome.forwarded += 1
            except (ConnectionClosed, WebSocketDisconnect, RuntimeError):
                return

        tasks = {asyncio.ensure_future(to_caller()), asyncio.ensure_future(to_engine())}
        if still_authorized is not None:
            tasks.add(asyncio.create_task(check_idle()))
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    with contextlib.suppress(RuntimeError, WebSocketDisconnect):
        if revoked:
            await websocket.close(code=1008, reason="access_changed")
        else:
            await websocket.close(code=sendable(upstream.close_code), reason=upstream.close_reason or "")

    return outcome
