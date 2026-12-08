"""Forward requests to a single sandbox after checking the conversation owner."""

import uuid
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from typing import Annotated
from urllib.parse import quote

import httpx
from crudauth import Principal
from fastapi import APIRouter, Depends, Request, WebSocket
from starlette.responses import JSONResponse, Response

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.auth.setup import auth
from ...infrastructure.composition import Lifecycle
from ...infrastructure.config.settings import settings
from ...infrastructure.database.session import local_session
from ..conversation.engine_status import EngineStatusError, engine_info
from ..conversation.recovery import ensure_runtime
from ..conversation.runtime import get_driver, provisioning
from ..conversation.status_sync import kept_metrics
from ..model.rotation import verify_secret_key
from ..model.routing import pin_available
from .access import authorize
from .allowlist import match, match_socket
from .bridge import bridge
from .instance import Target, acquire, active_state, hold_lease
from .keys import session_key
from .proxy import SandboxNotConnected, forward, new_client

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


async def _lease(conversation_id: str, principal: Principal, *, starts_work: bool = False) -> Target | None | Response:
    """Check the owner and lease the current runtime generation in the same transaction."""
    async with local_session() as db:
        access = await authorize(db, conversation_id, principal.user_id, scoped=carries_a_scope(principal), lock=True)
        if access is None:
            return _not_found()
        if starts_work and not await pin_available(db, conversation_id):
            return Response(
                status_code=409,
                content=b'{"detail":"A pinned credential is unavailable. Start a new conversation."}',
                media_type="application/json",
            )
        return await acquire(db, conversation_id, hold=True)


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
        if request.method == "GET" and path == f"/api/conversations/{matched.conversation_id}":
            try:
                info = await engine_info(get_client(), target.endpoint, key, conversation_id)
            except EngineStatusError:
                return Response(status_code=502, content=b"The conversation's sandbox did not answer.")
            if info is None:
                return _not_found()
            fields = (
                "id",
                "title",
                "created_at",
                "updated_at",
                "execution_status",
                "max_budget_per_run",
                "current_effort",
                "available_efforts",
            )
            return JSONResponse({**{name: info[name] for name in fields if name in info}, "metrics": kept_metrics(info)})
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

    lease = await _lease(conversation_id, principal, starts_work=matched.mutates)
    if isinstance(lease, Response):
        return lease
    target = lease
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
            config=await provisioning(db, principal.user_id),
            client=get_client(),
            disconnected_generation=target.key_generation if target is not None else None,
            scoped=carries_a_scope(principal),
        )
    lease = await _lease(conversation_id, principal, starts_work=matched.mutates)
    if isinstance(lease, Response):
        return lease
    target = lease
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
    lease = await _lease(conversation_id, principal)
    if isinstance(lease, Response):
        await websocket.close(code=NOT_FOUND_CLOSE)
        return

    target = lease
    if target is None:
        await websocket.close(code=1013, reason="sandbox_unavailable")
        return

    key = session_key(settings.SECRET_KEY, conversation_id, target.key_generation)

    async def still_authorized() -> bool:
        sid = principal.metadata.get("session_id")
        if sid:
            # The idle watch must never extend the caller's session on its own.
            if not await auth.sessions.validate_session(sid, update_activity=False):
                return False
        async with local_session() as db:
            if not sid:
                transport = next((t for t in auth.transports if t.name == principal.transport), None)
                live_grant = getattr(transport, "socket_grant_active", None)
                if live_grant is None or not await live_grant(principal, db):
                    return False
            return await pin_available(db, conversation_id)

    async with hold_lease(conversation_id, target):
        await bridge(
            websocket,
            target.endpoint,
            conversation_id,
            key,
            True,
            _after_seq(websocket),
            still_authorized=still_authorized,
        )
