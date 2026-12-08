"""The conversation routes the API answers itself: the list, the batch read, start, update and delete.

Mounted at the app root and ahead of the gateway, whose catch-all would otherwise take them.
Every other route of a conversation is the engine's, reached through the gateway.
"""

from typing import Annotated, Any
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Path, Query, Response
from nexus.sdk.conversation.event_page import EventSortOrder
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ...infrastructure.http_exceptions import UnprocessableEntityException
from ..gateway.access import authorize
from ..gateway.instance import acquire, active_state, hold_lease
from ..gateway.keys import session_key
from ..gateway.public_events import public_page
from ..gateway.routes import get_client
from ..gateway.throttle import costly
from ..model.routing_schemas import EffortSettings
from .creation import create
from .cursor import InvalidCursorError
from .deletion import remove
from .exceptions import ConversationNotFoundError, SandboxHistoryUnavailableError
from .history import read_effort, read_history
from .launch import SessionDirs, session_dirs
from .recovery import ensure_runtime
from .runtime import get_driver, provisioning, stop_runtime
from .schemas import (
    ConversationBatch,
    ConversationCreate,
    ConversationDraft,
    ConversationListQuery,
    ConversationPage,
    ConversationRead,
    ConversationUpdate,
)
from .service import ConversationService

router = APIRouter(prefix="/api/conversations", tags=["Conversations"])
service = ConversationService()


@router.get("", response_model=ConversationPage, summary="List the conversations you can see")
async def search_conversations(
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    query: Annotated[ConversationListQuery, Query()],
) -> ConversationPage:
    """One page of the caller's conversations, most recently updated first."""
    try:
        return await service.list_page(
            principal.user_id, db, limit=query.limit, page_id=query.page_id, project_id=query.project_id
        )
    except InvalidCursorError as error:
        raise UnprocessableEntityException(detail="Unknown page id.") from error


@router.post("/batch", response_model=list[ConversationRead | None], summary="Read several conversations at once")
async def batch_get_conversations(
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    payload: ConversationBatch,
) -> list[ConversationRead | None]:
    """The conversations asked for, in order, with null for any the caller may not see."""
    return await service.batch_get(payload.ids, principal.user_id, db)


@router.get("/{conversation_id}/effort", response_model=EffortSettings | None, summary="Read saved reasoning options")
async def conversation_effort(
    conversation_id: UUID,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> EffortSettings | None:
    identifier = str(conversation_id)
    row = await authorize(db, identifier, principal.user_id, scoped=carries_a_scope(principal))
    if row is None:
        raise ConversationNotFoundError()
    return await read_effort(session_dirs(settings.SANDBOX_DATA_DIR, identifier), identifier)


@router.get("/draft", response_model=ConversationDraft, summary="Find the latest unsent conversation")
async def conversation_draft(
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    project_id: Annotated[int | None, Query(gt=0)] = None,
) -> ConversationDraft:
    identifier = await service.empty_draft(
        db, principal.user_id, project_id, settings.SANDBOX_DATA_DIR, scoped=carries_a_scope(principal)
    )
    return ConversationDraft(id=UUID(identifier) if identifier else None)


@router.get("/{conversation_id}/resources", summary="Read the resource versions injected at creation")
async def conversation_resources(conversation_id: UUID, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> dict:
    row = await authorize(db, str(conversation_id), principal.user_id, scoped=carries_a_scope(principal))
    if row is None:
        raise ConversationNotFoundError()
    fields = {"name", "skill_id", "mcp_server_id", "version_id", "scope", "transport", "reason"}
    return {
        kind: [{key: val for key, val in entry.items() if key in fields} for entry in row.injected.get(kind, [])]
        for kind in ("skills", "mcp", "mcp_skipped")
    }


async def _legacy_history(
    db: AsyncSession, principal: CurrentPrincipalDep, dirs: SessionDirs, identifier: str, filters: dict[str, Any]
) -> dict | None:
    # Pinned legacy images can write owner-only events after the one-time upgrade.
    # While live, read through the leased engine; do not chmod a writable event directory.
    target = await acquire(db, identifier, hold=True)
    if target is not None:
        try:
            async with hold_lease(identifier, target):
                answer = await get_client().get(
                    f"{target.endpoint}/api/conversations/{identifier}/events/search",
                    params={key: value for key, value in filters.items() if value is not None},
                    headers={"x-session-api-key": session_key(settings.SECRET_KEY, identifier, target.key_generation)},
                )
                answer.raise_for_status()
                data = answer.json()
                if isinstance(data, dict) and isinstance(data.get("items"), list):
                    return data
        except (httpx.HTTPError, ValueError):
            pass
        raise SandboxHistoryUnavailableError()

    # Serialize the offline repair with any concurrent restore or deletion.
    if await authorize(db, identifier, principal.user_id, scoped=carries_a_scope(principal), lock=True) is None:
        raise ConversationNotFoundError()
    if await active_state(db, identifier) is not None:
        raise SandboxHistoryUnavailableError()
    # Another request may already have repaired this log while we waited.
    try:
        return await read_history(dirs, identifier, **filters)
    except SandboxHistoryUnavailableError as error:
        if not isinstance(error.__cause__, PermissionError):
            raise
        try:
            await get_driver().share_stopped_history(identifier, dirs.root, settings.SANDBOX_IMAGE)
        except RuntimeError as failure:
            raise SandboxHistoryUnavailableError() from failure
        return await read_history(dirs, identifier, **filters)


@router.get("/{conversation_id}/history", summary="Read a conversation's events without opening its sandbox")
async def conversation_history(
    conversation_id: Annotated[UUID, Path(description="Conversation ID")],
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    page_id: Annotated[str | None, Query(description="The next_page_id of the previous page")] = None,
    limit: Annotated[int, Query(gt=0, le=100)] = 100,
    kind: Annotated[str | None, Query(description="Only events of this kind")] = None,
    source: Annotated[str | None, Query(description="Only events from this source")] = None,
    body: Annotated[str | None, Query(description="Only messages containing this text")] = None,
    sort_order: Annotated[EventSortOrder, Query()] = EventSortOrder.TIMESTAMP,
) -> dict:
    """One page of events, read from the data volume, in the shape of the engine's events search.

    The conversation's sandbox is never started for history. A conversation that never ran has an empty page.
    """
    identifier = str(conversation_id)
    row = await authorize(db, identifier, principal.user_id, scoped=carries_a_scope(principal))
    if row is None:
        raise ConversationNotFoundError()
    dirs = session_dirs(settings.SANDBOX_DATA_DIR, identifier)
    filters = dict(page_id=page_id, limit=limit, kind=kind, source=source, body=body, sort_order=sort_order)
    try:
        page = await read_history(dirs, identifier, **filters)
    except SandboxHistoryUnavailableError as error:
        if not isinstance(error.__cause__, PermissionError):
            raise
        page = await _legacy_history(db, principal, dirs, identifier, filters)

    result: dict = public_page(page if page is not None else {"items": [], "next_page_id": None})

    return result


@router.patch("/{conversation_id}", response_model=ConversationRead, summary="Update your conversation metadata")
async def update_conversation(
    conversation_id: Annotated[UUID, Path(description="Conversation ID")],
    payload: ConversationUpdate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> ConversationRead:
    """Change the title, tags or project association of your conversation."""
    return await service.update(str(conversation_id), principal.user_id, payload, db, scoped=carries_a_scope(principal))


@router.post("/{conversation_id}/runtime/ensure", status_code=204, summary="Open a conversation's sandbox")
async def ensure_conversation_runtime(conversation_id: UUID, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    await ensure_runtime(
        db,
        str(conversation_id),
        principal.user_id,
        driver=get_driver(),
        config=await provisioning(db, principal.user_id),
        client=get_client(),
        scoped=carries_a_scope(principal),
    )
    return Response(status_code=204)


@router.post("/{conversation_id}/runtime/stop", status_code=204, summary="Stop a conversation's sandbox")
async def stop_conversation_runtime(conversation_id: UUID, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    await stop_runtime(db, str(conversation_id), principal.user_id, get_driver(), scoped=carries_a_scope(principal))
    return Response(status_code=204)


@router.post(
    "",
    response_model=ConversationRead,
    status_code=201,
    summary="Start a conversation",
    dependencies=[Depends(costly)],
)
async def create_conversation(
    payload: ConversationCreate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> ConversationRead:
    """Start a conversation in its own sandbox; answers once its engine has created it."""
    conversation_id = await create(
        db,
        principal.user_id,
        payload,
        driver=get_driver(),
        config=await provisioning(db, principal.user_id),
        client=get_client(),
        interactive=not carries_a_scope(principal),
    )
    [started] = await service.batch_get([UUID(conversation_id)], principal.user_id, db)
    if started is None:
        raise ConversationNotFoundError()

    return started


@router.delete("/{conversation_id}", summary="Delete a conversation")
async def delete_conversation(
    conversation_id: Annotated[UUID, Path(description="Conversation ID")],
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> dict[str, bool]:
    """Delete a conversation and stop its sandbox; only its creator may."""
    await remove(db, str(conversation_id), principal.user_id, driver=get_driver(), scoped=carries_a_scope(principal))

    return {"success": True}
