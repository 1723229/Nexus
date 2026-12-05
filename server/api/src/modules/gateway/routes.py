"""The gateway's routes: a signed-in member reaches one conversation's engine, and nothing else.

Mounted at the app root, since the engine's own paths are what the frontend already speaks. A
request is matched against the allowlist first, then the caller is looked up for that
conversation, then read-only callers are held to reads, and only then is a lease taken on the
running container and the request signed with that conversation's own key. Whatever the caller
may not see answers 404, the same as an id that was never used.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from typing import Annotated
from urllib.parse import quote

import httpx
from crudauth import Principal
from fastapi import APIRouter, Depends, Request, WebSocket
from starlette.responses import Response

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.auth.setup import auth
from ...infrastructure.composition import Lifecycle
from ...infrastructure.config.settings import settings
from ...infrastructure.database.session import local_session
from ..conversation.recovery import ensure_runtime
from ..conversation.runtime import get_driver, provisioning
from ..model.rotation import verify_secret_key
from .access import OWNER, Access, authorize
from .allowlist import match, match_socket
from .bridge import bridge
from .instance import Target, acquire, active_state, hold_lease
from .keys import session_key
from .proxy import SandboxNotConnected, forward, new_client
from .viewer import http_allowed

NOT_FOUND_CLOSE = 4004
UNAUTHENTICATED_CLOSE = 4001
RETRY_AFTER_SECONDS = "5"

METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]

router = APIRouter(tags=["Gateway"])

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """The client every forwarded request of this worker shares."""
    global _client
    if _client is None:
        _client = new_client()

    return _client


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


async def check_secret_key() -> None:
    """Refuse to start under a SECRET_KEY other than the one the data volume was written under."""
    verify_secret_key(settings.SANDBOX_DATA_DIR, settings.SECRET_KEY)


lifecycle = Lifecycle("gateway", startup=check_secret_key, shutdown=(close_client,))


def canonical(conversation_id: str) -> str:
    """The one spelling of a conversation id the rows and the keys are written under."""
    return str(uuid.UUID(conversation_id))


def _not_found() -> Response:
    return Response(status_code=404, content=b'{"detail":"Not Found"}', media_type="application/json")


async def _lease(conversation_id: str, principal: Principal, method: str) -> tuple[Access, Target | None] | Response:
    """Authorize and acquire the matching runtime generation before a move can change the workspace."""
    async with local_session() as db:
        access = await authorize(db, conversation_id, principal.user_id, scoped=carries_a_scope(principal), lock=True)
        if access is None:
            return _not_found()
        if not http_allowed(method, access.can_write):
            return Response(status_code=403, content=b'{"detail":"Read-only access."}', media_type="application/json")
        return access, await acquire(db, conversation_id, hold=True)


async def _unavailable(conversation_id: str) -> Response:
    async with local_session() as db:
        state = await active_state(db, conversation_id)

    detail = "starting or stopping" if state is not None else "not running"

    return Response(
        status_code=503,
        headers={"Retry-After": RETRY_AFTER_SECONDS},
        content=f'{{"detail":"The conversation\'s sandbox is {detail}."}}'.encode(),
        media_type="application/json",
    )


async def traffic_lifetime() -> AsyncIterator[AsyncExitStack]:
    async with AsyncExitStack() as lifetime:
        yield lifetime


@router.api_route("/api/conversations/{path:path}", methods=METHODS, include_in_schema=False)
async def gateway_http(
    request: Request,
    principal: CurrentPrincipalDep,
    lifetime: Annotated[AsyncExitStack, Depends(traffic_lifetime, scope="request")],
) -> Response:
    """Forward a listed engine route of a conversation the caller may reach."""
    matched = match(request.method, request.url.path)
    if matched is None:
        return _not_found()

    conversation_id = canonical(matched.conversation_id)

    async def send(target: Target) -> Response:
        await lifetime.enter_async_context(hold_lease(conversation_id, target))
        key = session_key(settings.SECRET_KEY, conversation_id, target.key_generation)
        path = request.url.path
        if "/workspace/" in path:
            # Preserve literal percent signs in filenames across the second HTTP hop.
            response = await forward(request, target.endpoint, quote(path, safe="/"), key, get_client())
            request.state.workspace_preview = True
            response.headers["Content-Security-Policy"] = (
                "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
                "style-src 'unsafe-inline'; img-src data:; font-src data:; "
                "form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
            )
            response.headers["Cache-Control"] = "private, no-store"
            return response
        return await forward(request, target.endpoint, path, key, get_client())

    lease = await _lease(conversation_id, principal, request.method)
    if isinstance(lease, Response):
        return lease
    _, target = lease
    if target is not None:
        answer = await send(target)
        if not matched.wakes_runtime or not isinstance(answer, SandboxNotConnected):
            return answer
    elif not matched.wakes_runtime:
        return await _unavailable(conversation_id)

    # No write reached an engine. Restore and recheck access before sending the original stream.
    async with local_session() as db:
        await ensure_runtime(
            db,
            conversation_id,
            principal.user_id,
            driver=get_driver(),
            config=provisioning(),
            client=get_client(),
            disconnected_generation=target.key_generation if target is not None else None,
        )
    lease = await _lease(conversation_id, principal, request.method)
    if isinstance(lease, Response):
        return lease
    _, target = lease
    if target is None:
        return await _unavailable(conversation_id)

    return await send(target)


async def _socket_principal(websocket: WebSocket) -> Principal | None:
    """Who the handshake belongs to, read from its cookies the way a plain GET would be.

    crudauth resolves a principal from a ``Request`` only, and a ``Request`` insists on an http
    scope, so the handshake's scope is copied with that type and the safe method.
    """
    scope = dict(websocket.scope)
    scope["type"] = "http"
    scope["method"] = "GET"

    return await auth.resolve_principal(Request(scope))


def _after_seq(websocket: WebSocket) -> int | None:
    asked = websocket.query_params.get("after_seq")
    try:
        return None if asked is None else int(asked)
    except ValueError:
        return None


@router.websocket("/sockets/session/{conversation_id}")
async def gateway_socket(websocket: WebSocket) -> None:
    """Bridge the caller's session socket to the conversation's engine."""
    raw = match_socket(websocket.url.path)
    if raw is None:
        await websocket.close(code=NOT_FOUND_CLOSE)
        return

    principal = await _socket_principal(websocket)
    if principal is None:
        await websocket.close(code=UNAUTHENTICATED_CLOSE)
        return

    conversation_id = canonical(raw)
    lease = await _lease(conversation_id, principal, "GET")
    if isinstance(lease, Response):
        await websocket.close(code=NOT_FOUND_CLOSE)
        return

    access, target = lease
    if target is None:
        await websocket.close(code=1013, reason="sandbox_unavailable")
        return

    key = session_key(settings.SECRET_KEY, conversation_id, target.key_generation)

    async def still_authorized() -> bool:
        async with local_session() as db:
            held = await authorize(db, conversation_id, principal.user_id, scoped=carries_a_scope(principal))
        return held is not None and held.role == access.role

    async with hold_lease(conversation_id, target):
        await bridge(
            websocket,
            target.endpoint,
            conversation_id,
            key,
            access.can_write,
            _after_seq(websocket),
            # A move stops the personal runtime before publishing its new project.
            still_authorized=still_authorized if access.role != OWNER else None,
        )
