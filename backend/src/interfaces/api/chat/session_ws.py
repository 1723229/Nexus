"""The session websocket of a conversation: the first frame signs in, then history, live frames and commands.

The address is /api/conversations/{id}/session, with ?after_seq=N to continue from the last event seen (-1: the whole
history; left out: live frames only).  No credential travels in the URL.  The first frame must be {type: auth, token} within
10 seconds, or the socket closes with 4401; a conversation the account cannot reach closes it with 4004, a full bus or too
many sockets of one account with 1013, and a client too slow to read with 1013 as well, after which it connects again with
its last seq and loses nothing durable.  The origin of a browser must be one the API allows for CORS.

The token is checked once, at the handshake.  Every few minutes the account is looked at again, so a socket does not
outlive a deleted or deactivated account by more than that.  A command that was received is carried out whether or not the
socket is still open when it finishes.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from typing import Any

from crudauth import Principal
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ....infrastructure.config.settings import get_settings
from ....infrastructure.database.session import get_session_factory
from ....modules.common.exceptions import DomainError
from ....modules.conversation.service import ConversationService
from ....modules.project.policy import can_manage_project
from ....modules.project.service import ProjectService
from ....modules.session import protocol
from ....modules.session.connection import ConnectionWriter
from ....modules.session.follow import Follower
from ....modules.session.pubsub import MaxSubscribersError
from ....modules.session.ws_auth import principal_for_token, still_active
from .session_commands import CommandHandler

logger = logging.getLogger(__name__)

router = APIRouter()

# The defaults are what the protocol promises; the environment can shorten them for a test that has to wait them out.
AUTH_SECONDS = float(os.environ.get("SESSION_WS_AUTH_SECONDS", "10"))
RECHECK_SECONDS = float(os.environ.get("SESSION_WS_RECHECK_SECONDS", "300"))
MAX_SOCKETS_PER_USER = 20

UNAUTHORIZED = 4401
NOT_FOUND = 4004
FORBIDDEN_ORIGIN = 4403
OVERLOADED = 1013

_open: dict[int, int] = {}


async def _close(websocket: WebSocket, code: int, reason: str = "") -> None:
    with contextlib.suppress(Exception):
        await websocket.close(code=code, reason=reason)


async def _authenticate(websocket: WebSocket) -> Principal | None:
    try:
        raw = await asyncio.wait_for(websocket.receive_text(), AUTH_SECONDS)
        token = protocol.parse_auth(raw)
    except (TimeoutError, WebSocketDisconnect, protocol.ProtocolError, KeyError, RuntimeError):
        return None
    return await principal_for_token(token)


async def _may_write(conversation_id: int, user_id: int) -> bool | None:
    """Whether the account may send commands; None when it may not even read the conversation."""
    async with get_session_factory()() as db:
        try:
            conversation = await ConversationService().get_for_user(conversation_id, user_id, db)
            role = await ProjectService().role_for_user(conversation.project_id, user_id, db)
        except DomainError:
            return None
    return can_manage_project(role)


async def _command(raw: str, handler: CommandHandler, writer: ConnectionWriter) -> None:
    request_id: str | None = None
    try:
        command = protocol.parse_command(raw)
        request_id = command.client_request_id
        result: dict[str, Any] = await asyncio.shield(handler.handle(command))
    except protocol.ProtocolError as error:
        writer.offer(protocol.error_frame(error.code, str(error), request_id or protocol.request_id_of(raw)))
        return
    except DomainError as error:
        writer.offer(protocol.error_frame(type(error).__name__, str(error), request_id))
        return
    except Exception:
        logger.exception("a session command failed")
        writer.offer(protocol.error_frame("internal_error", "The command could not be carried out", request_id))
        return
    writer.offer({"type": "ack", "client_request_id": request_id, **result})


async def _serve(
    websocket: WebSocket, conversation_id: int, principal: Principal, may_write: bool, after_seq: int | None
) -> None:
    writer = ConnectionWriter(websocket.send_text)
    follower = Follower(conversation_id, writer, get_session_factory())
    handler = CommandHandler(conversation_id, principal, may_write)
    try:
        await follower.start(after_seq)
    except MaxSubscribersError:
        await _close(websocket, OVERLOADED, "too many subscribers")
        return

    async def receive() -> None:
        while True:
            await _command(await websocket.receive_text(), handler, writer)

    async def recheck() -> None:
        while True:
            await asyncio.sleep(RECHECK_SECONDS)
            if not await still_active(principal.user_id):
                return

    jobs = {
        asyncio.create_task(receive(), name="ws-receive"): 1000,
        asyncio.create_task(writer.run(), name="ws-send"): 1011,
        asyncio.create_task(follower.keep_up(), name="ws-follow"): 1011,
        asyncio.create_task(writer.overflowed.wait(), name="ws-overflow"): OVERLOADED,
        asyncio.create_task(recheck(), name="ws-recheck"): UNAUTHORIZED,
    }
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
    finally:
        follower.stop()
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
    await _close(websocket, jobs[next(iter(done))])


@router.websocket("/conversations/{conversation_id}/session")
async def session_socket(websocket: WebSocket, conversation_id: int, after_seq: int | None = None) -> None:
    origin = websocket.headers.get("origin")
    if origin and origin not in get_settings().CORS_ORIGINS_LIST:
        await websocket.close(code=FORBIDDEN_ORIGIN)
        return
    await websocket.accept()
    principal = await _authenticate(websocket)
    if principal is None:
        await _close(websocket, UNAUTHORIZED, "sign in first")
        return
    may_write = await _may_write(conversation_id, principal.user_id)
    if may_write is None:
        await _close(websocket, NOT_FOUND, "conversation not found")
        return
    user_id = principal.user_id
    if _open.get(user_id, 0) >= MAX_SOCKETS_PER_USER:
        await _close(websocket, OVERLOADED, "too many connections")
        return
    _open[user_id] = _open.get(user_id, 0) + 1
    try:
        await _serve(websocket, conversation_id, principal, may_write, after_seq)
    finally:
        _open[user_id] -= 1
        if _open[user_id] <= 0:
            del _open[user_id]
