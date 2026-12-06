"""The conversation routes the API answers itself: the list, the batch read, start, update and delete.

Mounted at the app root and ahead of the gateway, whose catch-all would otherwise take them.
Every other route of a conversation is the engine's, reached through the gateway.
"""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.dependencies import AsyncSessionDep
from ...infrastructure.http_exceptions import UnprocessableEntityException
from ..gateway.access import authorize
from ..gateway.routes import get_client
from ..gateway.throttle import costly
from .creation import create
from .cursor import InvalidCursorError
from .deletion import remove
from .exceptions import ConversationNotFoundError
from .recovery import ensure_runtime
from .runtime import get_driver, provisioning, stop_runtime
from .schemas import (
    ConversationBatch,
    ConversationCreate,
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
        config=provisioning(),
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
        config=provisioning(),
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
