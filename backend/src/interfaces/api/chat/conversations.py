from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Body, Query
from sqlalchemy import select, update

from ....infrastructure.auth.deps import CurrentPrincipalDep
from ....infrastructure.dependencies import AsyncSessionDep
from ....modules.common.exceptions import ResourceNotFoundError, ValidationError
from ....modules.common.pagination import IntIdDep
from ....modules.conversation.artifacts import find_all_artifacts, replace_artifact_content
from ....modules.conversation.models import Conversation, ConversationMessage
from ....modules.conversation.service import ConversationService
from ....modules.project.models import ProjectMember
from ....modules.share.models import SharedLink
from .common import conversation_from_payload, conversation_payload, message_payload

router = APIRouter()
MIN_DATETIME = datetime.min.replace(tzinfo=UTC)


@router.post("/messages/artifact/{message_id}")
async def edit_artifact(
    message_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """Persist an inline artifact edit using the existing message record."""
    index = body.get("index")
    original = body.get("original")
    updated = body.get("updated")
    if not isinstance(index, int) or index < 0 or not isinstance(original, str) or not isinstance(updated, str):
        raise ValidationError("index, original and updated are required")
    message = await ConversationService().get_message(message_id, principal.user_id, db)
    try:
        raw_blocks = json.loads(message.content_json) if message.content_json else []
    except json.JSONDecodeError:
        raw_blocks = []
    blocks = raw_blocks if isinstance(raw_blocks, list) else []
    text_parts = [item for item in blocks if isinstance(item, dict)]
    artifacts = find_all_artifacts(text_parts, message.content)
    if index >= len(artifacts):
        raise ValidationError("Artifact index out of bounds")
    target = artifacts[index]
    updated_part = replace_artifact_content(target, original, updated)
    if updated_part is None:
        raise ValidationError("Original content not found in target artifact")
    old_content = message.content
    old_content_json = message.content_json
    if target.source == "content" and target.part_index is not None:
        part = blocks[target.part_index]
        if not isinstance(part, dict):
            raise ValidationError("Artifact content is invalid")
        part["text"] = updated_part
        new_content_json = json.dumps(blocks, ensure_ascii=False)
        new_content = old_content.replace(target.text, updated_part, 1)
    else:
        new_content = updated_part
        new_content_json = json.dumps([{"type": "text", "text": new_content}], ensure_ascii=False)
    result = await db.execute(
        update(ConversationMessage)
        .where(
            ConversationMessage.message_id == message_id,
            ConversationMessage.content == old_content,
            ConversationMessage.content_json == old_content_json,
        )
        .values(content=new_content, content_json=new_content_json)
    )
    if int(getattr(result, "rowcount", 0)) != 1:
        await db.rollback()
        raise ValidationError("Artifact changed while editing; reload the message and try again")
    message.content = new_content
    message.content_json = new_content_json
    await db.commit()
    return {
        "conversationId": str(message.conversation_id),
        "content": json.loads(new_content_json),
        "text": message.content,
    }


@router.get("/convos")
async def list_conversations(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    search: str | None = Query(default=None),
    project_id: str | None = Query(default=None, alias="projectId"),
    sort_by: str = Query(default="updatedAt", alias="sortBy"),
    sort_direction: str = Query(default="desc", alias="sortDirection"),
    endpoints: str | None = Query(default=None),
    has_files: bool | None = Query(default=None, alias="hasFiles"),
    shared_only: bool | None = Query(default=None, alias="sharedOnly"),
) -> dict[str, Any]:
    if sort_by not in {"title", "createdAt", "updatedAt"}:
        raise ValidationError("sortBy is invalid")
    if sort_direction not in {"asc", "desc"}:
        raise ValidationError("sortDirection is invalid")
    conversations = await ConversationService().list_for_user(principal.user_id, db)
    if endpoints:
        allowed_endpoints = {value.strip() for value in endpoints.split(",") if value.strip()}
        conversations = [item for item in conversations if item.provider in allowed_endpoints]
    if project_id is not None:
        if project_id.casefold() == "unassigned":
            conversations = []
        else:
            try:
                project_value = int(project_id)
            except ValueError as error:
                raise ValidationError("projectId must be an integer or unassigned") from error
            conversations = [item for item in conversations if item.project_id == project_value]
    if has_files is not None and conversations:
        file_conversation_ids = set(
            (
                await db.scalars(
                    select(ConversationMessage.conversation_id).where(
                        ConversationMessage.conversation_id.in_([item.id for item in conversations]),
                        ConversationMessage.files_json.is_not(None),
                        ConversationMessage.files_json != "[]",
                    )
                )
            ).all()
        )
        conversations = [item for item in conversations if (item.id in file_conversation_ids) is has_files]
    if shared_only and conversations:
        shared_ids = set(
            (
                await db.scalars(
                    select(SharedLink.conversation_id).where(
                        SharedLink.conversation_id.in_([item.id for item in conversations]),
                        SharedLink.active.is_(True),
                    )
                )
            ).all()
        )
        conversations = [item for item in conversations if item.id in shared_ids]
    if search:
        needle = search.casefold()
        matching_message_ids = set(
            (
                await db.scalars(
                    select(ConversationMessage.conversation_id).where(
                        ConversationMessage.conversation_id.in_([item.id for item in conversations]),
                        ConversationMessage.content.ilike(f"%{search}%"),
                    )
                )
            ).all()
        )
        conversations = [item for item in conversations if needle in item.title.casefold() or item.id in matching_message_ids]
    if sort_by == "title":
        conversations.sort(key=lambda item: item.title.casefold(), reverse=sort_direction == "desc")
    elif sort_by == "createdAt":
        conversations.sort(key=lambda item: item.created_at, reverse=sort_direction == "desc")
    else:
        conversations.sort(key=lambda item: item.updated_at or MIN_DATETIME, reverse=sort_direction == "desc")
    offset = 0
    if cursor:
        try:
            offset = int(cursor)
        except ValueError as error:
            raise ValidationError("cursor must be an integer") from error
        if offset < 0:
            raise ValidationError("cursor must be non-negative")
    page = conversations[offset : offset + limit]
    next_offset = offset + len(page)
    return {
        "conversations": [conversation_payload(item) for item in page],
        "nextCursor": str(next_offset) if next_offset < len(conversations) else None,
    }


@router.post("/convos")
async def create_conversation(
    principal: CurrentPrincipalDep, db: AsyncSessionDep, body: dict[str, Any] = Body(default_factory=dict)
) -> dict[str, Any]:
    conversation, _ = await conversation_from_payload(body, principal, db)
    return conversation_payload(conversation)


@router.get("/convos/gen_title/{conversation_id}")
async def generated_title(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    """Return the persisted title through LibreChat's title-generation query."""
    conversation = await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    return {"title": conversation.title, "titleSetByUser": False, "titleRevision": 0}


@router.get("/convos/{conversation_id}/subagents")
async def list_subagents(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
) -> dict[str, Any]:
    """Return the bounded native subagent index for a conversation."""
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    return {"parentConversationId": str(conversation_id), "children": [], "childrenTruncated": False}


@router.get("/convos/{conversation_id}/background-tasks")
async def list_background_tasks(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
) -> dict[str, Any]:
    """Return persisted background-task state in the native client shape."""
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    return {"conversationId": str(conversation_id), "tasks": [], "complete": True, "cancellable": False}


@router.post("/convos/{conversation_id}/background-tasks/cancel")
async def cancel_background_tasks(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """Acknowledge cancellation requests for the currently empty task catalog."""
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    task_ids = body.get("taskIds")
    if not isinstance(task_ids, list):
        task_ids = []
    return {"results": [{"taskId": str(task_id), "status": "not_found"} for task_id in task_ids]}


@router.get("/convos/{conversation_id}")
async def get_conversation(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    conversation = await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    return conversation_payload(conversation)


@router.get("/convos/{conversation_id}/messages")
async def get_messages(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> list[dict[str, Any]]:
    messages = await ConversationService().messages(conversation_id, principal.user_id, db)
    return [message_payload(message) for message in messages]


@router.get("/messages")
async def search_messages(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    cursor: str | None = Query(default=None),
    sort_by: str = Query(default="createdAt", alias="sortBy"),
    sort_direction: str = Query(default="desc", alias="sortDirection"),
    page_size: int = Query(default=25, ge=1, le=100, alias="pageSize"),
    conversation_id: str | None = Query(default=None, alias="conversationId"),
    message_id: str | None = Query(default=None, alias="messageId"),
    search: str | None = Query(default=None, max_length=256),
) -> dict[str, Any]:
    """Return a paginated, ownership-scoped message search result.

    LibreChat uses this collection endpoint for the global message-search page.
    Conversation history continues to use ``/messages/{conversation_id}``, so
    both contracts share the same message projection without exposing another
    user's project data.
    """
    if sort_by not in {"endpoint", "createdAt", "updatedAt"}:
        raise ValidationError("sortBy is invalid")
    if sort_direction not in {"asc", "desc"}:
        raise ValidationError("sortDirection is invalid")

    query = (
        select(ConversationMessage)
        .join(Conversation, Conversation.id == ConversationMessage.conversation_id)
        .join(ProjectMember, ProjectMember.project_id == Conversation.project_id)
        .where(ProjectMember.user_id == principal.user_id)
    )
    if conversation_id is not None:
        try:
            parsed_conversation_id = int(conversation_id)
        except ValueError as error:
            raise ValidationError("conversationId must be an integer") from error
        if parsed_conversation_id < 1:
            raise ValidationError("conversationId must be positive")
        query = query.where(ConversationMessage.conversation_id == parsed_conversation_id)
    if message_id:
        query = query.where(ConversationMessage.message_id == message_id)
    if search:
        query = query.where(ConversationMessage.content.ilike(f"%{search}%"))

    sort_column = {
        "endpoint": ConversationMessage.endpoint,
        "createdAt": ConversationMessage.created_at,
        "updatedAt": ConversationMessage.updated_at,
    }[sort_by]
    query = query.order_by(sort_column.asc() if sort_direction == "asc" else sort_column.desc())
    query = query.order_by(ConversationMessage.id.asc() if sort_direction == "asc" else ConversationMessage.id.desc())

    offset = 0
    if cursor:
        try:
            offset = int(cursor)
        except ValueError as error:
            raise ValidationError("cursor must be an integer") from error
        if offset < 0:
            raise ValidationError("cursor must be non-negative")

    rows = list((await db.scalars(query.offset(offset).limit(page_size + 1))).all())
    has_more = len(rows) > page_size
    page = rows[:page_size]
    return {
        "messages": [message_payload(message) for message in page],
        "nextCursor": str(offset + page_size) if has_more else None,
    }


@router.get("/messages/{conversation_id}")
async def list_messages(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> list[dict[str, Any]]:
    """Serve the native LibreChat message collection URL."""
    messages = await ConversationService().messages(conversation_id, principal.user_id, db)
    return [message_payload(message) for message in messages]


@router.get("/messages/{conversation_id}/{message_id}")
async def get_message(
    conversation_id: IntIdDep, message_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep
) -> list[dict[str, Any]]:
    messages = await ConversationService().messages(conversation_id, principal.user_id, db)
    return [message_payload(message) for message in messages if message.message_id == message_id]


@router.put("/messages/{conversation_id}/{message_id}")
async def update_message(
    conversation_id: IntIdDep,
    message_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    message = await ConversationService().get_message(message_id, principal.user_id, db)
    if message.conversation_id != conversation_id:
        raise ResourceNotFoundError("Message not found")
    text = body.get("text") or body.get("content")
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("text is required")
    updated = await ConversationService().update_message(message_id, text, principal.user_id, db)
    return message_payload(updated)


@router.patch("/convos/{conversation_id}")
async def rename_conversation(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    title = body.get("title")
    if not isinstance(title, str) or not title.strip():
        raise ValidationError("title is required")
    conversation = await ConversationService().rename(conversation_id, title.strip()[:200], principal.user_id, db)
    return conversation_payload(conversation)


@router.delete("/convos/{conversation_id}", status_code=204)
async def delete_conversation(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> None:
    await ConversationService().delete(conversation_id, principal.user_id, db)


@router.get("/share/link/{conversation_id}")
async def shared_link_status(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    """Expose the native no-share state for conversations without a published link."""
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    return {"shareId": None, "conversationId": str(conversation_id), "success": True}
