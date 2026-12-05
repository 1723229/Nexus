"""The conversation routes the API answers itself: the list, the batch read, start, update and delete.

Mounted at the app root and ahead of the gateway, whose catch-all would otherwise take them.
Every other route of a conversation is the engine's, reached through the gateway.
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Response

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.dependencies import AsyncSessionDep
from ...infrastructure.http_exceptions import UnprocessableEntityException
from ..gateway.routes import get_client
from ..gateway.throttle import costly
from .creation import create
from .cursor import InvalidCursorError
from .deletion import remove
from .exceptions import ConversationNotFoundError, ReadOnlyConversationError
from .move import move
from .recovery import ensure_runtime
from .runtime import get_driver, provisioning, stop_runtime
from .schemas import IDS_MAX, ConversationCreate, ConversationMove, ConversationPage, ConversationRead, ConversationUpdate
from .service import ConversationService

PAGE_LIMIT_MAX = 100

router = APIRouter(prefix="/api/conversations", tags=["Conversations"])
service = ConversationService()


@router.get("/search", response_model=ConversationPage, summary="List the conversations you can see")
async def search_conversations(
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    limit: Annotated[int, Query(ge=1, le=PAGE_LIMIT_MAX)] = 20,
    page_id: Annotated[str | None, Query()] = None,
    sort_order: Annotated[Literal["UPDATED_AT_DESC"], Query()] = "UPDATED_AT_DESC",
) -> ConversationPage:
    """One page of the caller's conversations, most recently updated first."""
    try:
        return await service.list_page(principal.user_id, db, limit=limit, page_id=page_id)
    except InvalidCursorError as error:
        raise UnprocessableEntityException(detail="Unknown page id.") from error


@router.get("", response_model=list[ConversationRead | None], summary="Read several conversations at once")
async def batch_get_conversations(
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
    ids: Annotated[list[UUID], Query(max_length=IDS_MAX)],
) -> list[ConversationRead | None]:
    """The conversations asked for, in order, with null for any the caller may not see."""
    return await service.batch_get(ids, principal.user_id, db)


@router.patch("/{conversation_id}", response_model=ConversationRead, summary="Rename a conversation or replace its tags")
async def update_conversation(
    conversation_id: Annotated[UUID, Path(description="Conversation ID")],
    payload: ConversationUpdate,
    db: AsyncSessionDep,
    principal: CurrentPrincipalDep,
) -> ConversationRead:
    """Change the title or replace the whole tag map; the caller must be able to write."""
    return await service.update(str(conversation_id), principal.user_id, payload, db)


@router.post(
    "/{conversation_id}/project", status_code=204, summary="Move your conversation to a writable project or personal workspace"
)
async def move_conversation(
    conversation_id: UUID, payload: ConversationMove, db: AsyncSessionDep, principal: CurrentPrincipalDep
) -> Response:
    if carries_a_scope(principal):
        raise ReadOnlyConversationError()
    await move(db, str(conversation_id), principal.user_id, payload, get_driver, provisioning().data_dir)
    return Response(status_code=204)


@router.post("/{conversation_id}/runtime/ensure", status_code=204, summary="Open a conversation's sandbox")
async def ensure_conversation_runtime(conversation_id: UUID, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    await ensure_runtime(
        db, str(conversation_id), principal.user_id, driver=get_driver(), config=provisioning(), client=get_client()
    )
    return Response(status_code=204)


@router.post("/{conversation_id}/runtime/stop", status_code=204, summary="Stop a conversation's sandbox")
async def stop_conversation_runtime(conversation_id: UUID, db: AsyncSessionDep, principal: CurrentPrincipalDep) -> Response:
    await stop_runtime(db, str(conversation_id), principal.user_id, get_driver())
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
    """Delete a conversation and stop its sandbox; only its creator or a project maintainer may."""
    await remove(db, str(conversation_id), principal.user_id, driver=get_driver())

    return {"success": True}
