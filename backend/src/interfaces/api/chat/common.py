from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any, cast

from pydantic import ValidationError as SchemaError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ....infrastructure.auth.deps import CurrentPrincipalDep
from ....infrastructure.config.settings import settings
from ....modules.common.exceptions import ResourceExistsError, ResourceNotFoundError, ValidationError
from ....modules.conversation.models import ConversationMessage
from ....modules.conversation.schemas import ConversationCreate, MessageCreate
from ....modules.conversation.service import ConversationService
from ....modules.project.models import Project, ProjectMember
from ....modules.project.schemas import ProjectCreate
from ....modules.project.service import ProjectService
from ....modules.session import turns
from ....modules.session.artifacts import artifacts_mode_from_payload
from ....modules.session.models import SessionTurn
from ....modules.session.tasks import dispatch_turn
from ....modules.team.models import Team
from ....modules.team.schemas import TeamCreate
from ....modules.team.service import TeamService


def _decode(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def message_payload(message: ConversationMessage) -> dict[str, Any]:
    content_blocks = _decode(message.content_json, [{"type": "text", "text": message.content}])
    return {
        "id": message.message_id,
        "messageId": message.message_id,
        "conversationId": str(message.conversation_id),
        "parentMessageId": message.parent_message_id,
        "sender": message.sender,
        "role": message.role,
        "isCreatedByUser": message.is_created_by_user,
        "text": message.content,
        "content": content_blocks,
        "endpoint": message.endpoint,
        "model": message.model or settings.LLM_MODEL or "platform-default",
        "reasoningOverride": _decode(message.reasoning_override_json, None),
        "artifacts": message.artifacts_mode,
        "attachments": _decode(message.attachments_json, []),
        "files": _decode(message.files_json, []),
        "feedback": _decode(message.feedback_json, None),
        "isFinal": message.is_final,
        "error": message.error,
        "createdAt": message.created_at.isoformat() if message.created_at else None,
    }


def conversation_payload(conversation: Any) -> dict[str, Any]:
    agent_id = getattr(conversation, "agent_id", None)
    return {
        "conversationId": str(conversation.id),
        "id": str(conversation.id),
        "title": conversation.title,
        "endpoint": conversation.provider,
        "provider": conversation.provider,
        "model": getattr(conversation, "model", None) or settings.LLM_MODEL or "platform-default",
        "agentId": f"agent_{agent_id}" if agent_id is not None else None,
        "projectId": conversation.project_id,
        "chatProjectId": str(conversation.project_id) if conversation.project_id is not None else None,
        "createdAt": conversation.created_at.isoformat() if conversation.created_at else None,
        "updatedAt": conversation.updated_at.isoformat() if conversation.updated_at else None,
    }


def project_payload(
    project: Project,
    *,
    conversation_count: int = 0,
    last_conversation_at: Any = None,
    last_conversation_id: Any = None,
    file_count: int = 0,
    file_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Map the relational project record to LibreChat's native project shape."""
    return {
        "_id": str(project.id),
        "id": str(project.id),
        "name": project.name,
        "description": project.description or "",
        "instructions": project.instructions or "",
        "contextRevision": project.context_revision,
        "file_ids": file_ids or [],
        "hasInstructions": bool(project.instructions),
        "fileCount": file_count,
        "conversationCount": conversation_count,
        "lastConversationAt": last_conversation_at.isoformat() if last_conversation_at else None,
        "lastConversationId": str(last_conversation_id) if last_conversation_id else None,
        "createdAt": project.created_at.isoformat() if project.created_at else None,
        "updatedAt": project.updated_at.isoformat() if project.updated_at else None,
    }


async def default_project(user_id: int, db: AsyncSession) -> Project:
    project = await db.scalar(
        select(Project)
        .join(ProjectMember, ProjectMember.project_id == Project.id)
        .where(ProjectMember.user_id == user_id)
        .order_by(Project.id)
    )
    if project is not None:
        return project

    team_name = f"Personal workspace {user_id}"
    team = await db.scalar(select(Team).where(Team.created_by == user_id, Team.name == team_name))
    if team is None:
        team = await TeamService().create(TeamCreate(name=team_name, description=None), user_id, db)
    return await ProjectService().create(ProjectCreate(team_id=team.id, name="Default project", description=None), user_id, db)


async def conversation_from_payload(
    body: dict[str, Any], principal: CurrentPrincipalDep, db: AsyncSession
) -> tuple[Any, str | None]:
    conversation_service = ConversationService()
    raw_id = body.get("conversationId") or body.get("conversation_id")
    parent_message_id = body.get("parentMessageId") or body.get("parent_message_id")
    if raw_id and str(raw_id).lower() not in {"new", "null", "undefined"}:
        try:
            conversation_id = int(raw_id)
        except (TypeError, ValueError) as error:
            raise ValidationError("conversationId must be an integer or new") from error
        return await conversation_service.get_for_user(conversation_id, principal.user_id, db), parent_message_id

    raw_project_id = body.get("projectId") or body.get("project_id")
    if raw_project_id is not None:
        try:
            project = await ProjectService().get_for_user(int(raw_project_id), principal.user_id, db)
        except (TypeError, ValueError) as error:
            raise ValidationError("projectId must be an integer") from error
    else:
        project = await default_project(principal.user_id, db)
    endpoint = str(body.get("endpoint") or body.get("provider") or settings.ACP_DEFAULT_PROVIDER)
    raw_agent_id = body.get("agent_id") or body.get("agentId")
    agent_id: int | None = None
    if raw_agent_id not in (None, ""):
        value = str(raw_agent_id)
        numeric_value = value.removeprefix("agent_")
        if not numeric_value.isdigit() or int(numeric_value) < 1:
            raise ValidationError("agent_id must be agent_<number>")
        agent_id = int(numeric_value)
    title = str(body.get("title") or body.get("text") or "New conversation")[:200]
    conversation = await conversation_service.create(
        ConversationCreate(project_id=project.id, title=title, provider=endpoint, agent_id=agent_id), principal.user_id, db
    )
    return conversation, parent_message_id


Dispatch = Callable[[int], Awaitable[None]]


async def _queue_turn(
    conversation: Any,
    message: ConversationMessage,
    key: str | None,
    body: dict[str, Any],
    db: AsyncSession,
    dispatch: Dispatch,
) -> SessionTurn:
    """Queue the turn that answers ``message``, commit it with the message, and hand it to whoever runs turns.

    A busy conversation rolls back the message written beside it.  A turn found by its key was dispatched when it was
    created, so it is not dispatched again.
    """
    model = body.get("model")
    try:
        turn, created = await turns.create(
            db,
            conversation.id,
            conversation.provider,
            input_message_id=message.message_id,
            model=model if isinstance(model, str) and model else None,
            idempotency_key=key,
        )
    except turns.TurnBusyError:
        await db.rollback()
        raise
    await db.commit()
    await db.refresh(turn)
    if created:
        await dispatch(turn.id)
    return turn


async def create_turn(
    body: dict[str, Any], principal: CurrentPrincipalDep, db: AsyncSession, *, dispatch: Dispatch = dispatch_turn
) -> tuple[ConversationMessage, SessionTurn]:
    conversation, parent_message_id = await conversation_from_payload(body, principal, db)
    idempotency_key = body.get("clientId") or body.get("idempotencyKey") or body.get("clientRequestId")
    existing_message: ConversationMessage | None = None
    if idempotency_key is not None:
        key = str(idempotency_key)
        existing_message = await db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == conversation.id,
                ConversationMessage.idempotency_key == key,
            )
        )
        existing_turn = await db.scalar(
            select(SessionTurn).where(SessionTurn.conversation_id == conversation.id, SessionTurn.idempotency_key == key)
        )
        if existing_turn is not None:
            if existing_message is None:
                raise ResourceNotFoundError("Idempotent turn has no user message")
            return existing_message, existing_turn
    text = body.get("text") or body.get("content")
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("text is required")
    if idempotency_key is not None and existing_message is not None:
        return existing_message, await _queue_turn(conversation, existing_message, str(idempotency_key), body, db, dispatch)
    if body.get("isRegenerate") and isinstance(body.get("messageId"), str):
        # Answering the same question again: the message stays as it is and only a new turn is queued for it.
        asked_again = await db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == conversation.id,
                ConversationMessage.message_id == body["messageId"],
                ConversationMessage.role == "user",
            )
        )
        if asked_again is not None:
            again_key = str(idempotency_key) if idempotency_key is not None else None
            return asked_again, await _queue_turn(conversation, asked_again, again_key, body, db, dispatch)
    service = ConversationService()
    message: ConversationMessage | None = None
    attachments = cast(list[dict[str, Any]], body.get("attachments")) if isinstance(body.get("attachments"), list) else []
    files = cast(list[dict[str, Any]], body.get("files")) if isinstance(body.get("files"), list) else []
    reasoning_override = body.get("reasoningOverride") or body.get("reasoning_override")
    if reasoning_override is not None and not isinstance(reasoning_override, dict):
        raise ValidationError("reasoningOverride must be an object")
    try:
        artifacts_mode = artifacts_mode_from_payload(body)
    except ValueError as error:
        raise ValidationError(str(error)) from error
    client_message_id = body.get("messageId")
    if client_message_id is not None:
        if not isinstance(client_message_id, str):
            raise ValidationError("messageId must be a string")
        taken = await db.scalar(select(ConversationMessage.id).where(ConversationMessage.message_id == client_message_id))
        if taken is not None:
            raise ResourceExistsError("A message with this id already exists")
    try:
        values = MessageCreate(
            content=text,
            message_id=client_message_id,
            idempotency_key=str(idempotency_key) if idempotency_key is not None else None,
            parent_message_id=parent_message_id,
            endpoint=body.get("endpoint") or conversation.provider,
            model=body.get("model"),
            reasoning_override=cast(dict[str, Any] | None, reasoning_override),
            artifacts_mode=artifacts_mode,
            attachments=attachments,
            files=files,
        )
    except SchemaError as error:
        raise ValidationError(
            "The message is not valid: " + "; ".join(str(item["loc"][-1]) for item in error.errors())
        ) from error
    try:
        message = await service.add_message(conversation.id, values, principal.user_id, db, commit=False)
    except IntegrityError:
        await db.rollback()
        if idempotency_key is None:
            raise
        message = await db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == conversation.id,
                ConversationMessage.idempotency_key == str(idempotency_key),
            )
        )
        if message is None:
            raise
    if message is None:
        raise ResourceNotFoundError("Message could not be persisted")
    queue_key = str(idempotency_key) if idempotency_key is not None else None
    return message, await _queue_turn(conversation, message, queue_key, body, db, dispatch)
