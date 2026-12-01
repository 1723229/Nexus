"""First-phase compatibility APIs for sharing, presets, feedback, search and traces."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Body, Query
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.config.settings import settings
from ...infrastructure.dependencies import AsyncSessionDep
from ...modules.common.exceptions import ResourceNotFoundError, ValidationError
from ...modules.common.pagination import IntIdDep
from ...modules.conversation.models import Conversation, ConversationMessage
from ...modules.conversation.schemas import ConversationCreate
from ...modules.conversation.service import ConversationService
from ...modules.preset.models import Preset
from ...modules.session.models import SessionTurn
from ...modules.share.models import SharedLink
from .chat.common import conversation_payload, default_project, message_payload

router = APIRouter(tags=["Platform Compatibility"])

FEEDBACK_TAGS: dict[str, set[str]] = {
    "thumbsUp": {"accurate_reliable", "creative_solution", "clear_well_written", "attention_to_detail"},
    "thumbsDown": {"not_matched", "inaccurate", "bad_style", "missing_image", "unjustified_refusal", "not_helpful", "other"},
}


def _preset_payload(row: Preset) -> dict[str, Any]:
    try:
        payload = json.loads(row.payload_json)
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    return {**payload, "presetId": row.preset_id, "user": str(row.user_id), "defaultPreset": row.is_default}


@router.get("/search/enable")
async def search_enabled() -> bool:
    return True


@router.get("/presets")
async def list_presets(principal: CurrentPrincipalDep, db: AsyncSessionDep) -> list[dict[str, Any]]:
    rows = list(
        (
            await db.scalars(
                select(Preset).where(Preset.user_id == principal.user_id).order_by(Preset.is_default.desc(), Preset.id)
            )
        ).all()
    )
    return [_preset_payload(row) for row in rows]


@router.post("/presets", status_code=201)
async def upsert_preset(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    raw_id = body.get("presetId")
    preset_id = str(raw_id) if raw_id not in (None, "") else uuid4().hex
    row = await db.scalar(select(Preset).where(Preset.user_id == principal.user_id, Preset.preset_id == preset_id))
    is_default = bool(body.get("defaultPreset", False))
    payload = dict(body)
    payload.pop("presetId", None)
    payload.pop("user", None)
    payload["defaultPreset"] = is_default
    if row is None:
        row = Preset(user_id=principal.user_id, payload_json=json.dumps(payload, ensure_ascii=False), preset_id=preset_id)
        row.is_default = is_default
        db.add(row)
    else:
        row.payload_json = json.dumps(payload, ensure_ascii=False)
        row.is_default = is_default
    if is_default:
        await db.execute(
            update(Preset).where(Preset.user_id == principal.user_id, Preset.preset_id != preset_id).values(is_default=False)
        )
    await db.commit()
    await db.refresh(row)
    return _preset_payload(row)


@router.post("/presets/delete")
async def delete_preset(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] | None = Body(default=None),
) -> dict[str, Any]:
    if not body or body.get("presetId") in (None, ""):
        result = await db.execute(delete(Preset).where(Preset.user_id == principal.user_id))
    else:
        result = await db.execute(
            delete(Preset).where(Preset.user_id == principal.user_id, Preset.preset_id == str(body["presetId"]))
        )
    await db.commit()
    return {"deleted": int(getattr(result, "rowcount", 0) or 0)}


async def _shared_payload(row: SharedLink, db: AsyncSession) -> dict[str, Any]:
    conversation = await db.get(Conversation, row.conversation_id)
    if conversation is None or not row.active:
        raise ResourceNotFoundError("Shared link not found")
    result = await db.execute(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation.id)
        .order_by(ConversationMessage.sequence)
    )
    messages = list(result.scalars().all())
    if row.target_message_id:
        target_index = next((index for index, item in enumerate(messages) if item.message_id == row.target_message_id), None)
        if target_index is not None:
            messages = messages[: target_index + 1]
    shared_messages: list[dict[str, Any]] = []
    for message in messages:
        projected = message_payload(message)
        projected.pop("feedback", None)
        shared_messages.append(projected)
    return {
        "conversationId": str(conversation.id),
        "shareId": row.share_id,
        "targetMessageId": row.target_message_id,
        "title": conversation.title,
        "messages": shared_messages,
        "createdAt": row.created_at.isoformat(),
        "updatedAt": (row.updated_at or row.created_at).isoformat(),
        "revision": str(row.revision),
        "snapshotFiles": row.snapshot_files,
        "hasConfiguredSender": False,
    }


@router.get("/share/{share_id}")
async def get_shared_messages(share_id: str, db: AsyncSessionDep) -> dict[str, Any]:
    row = await db.scalar(select(SharedLink).where(SharedLink.share_id == share_id, SharedLink.active.is_(True)))
    if row is None:
        raise ResourceNotFoundError("Shared link not found")
    return await _shared_payload(row, db)


@router.get("/share/link/{conversation_id}")
async def get_conversation_share_link(
    conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep
) -> dict[str, Any]:
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    row = await db.scalar(
        select(SharedLink).where(
            SharedLink.conversation_id == conversation_id,
            SharedLink.created_by == principal.user_id,
            SharedLink.active.is_(True),
        )
    )
    return {
        "shareId": row.share_id if row is not None else None,
        "conversationId": str(conversation_id),
        "success": True,
        **({"updatedAt": (row.updated_at or row.created_at).isoformat(), "revision": str(row.revision)} if row else {}),
    }


@router.get("/share")
async def list_shared_links(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    page_size: int = Query(default=25, ge=1, le=100, alias="pageSize"),
    cursor: str | None = Query(default=None),
    search: str | None = Query(default=None),
) -> dict[str, Any]:
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError as error:
            raise ValidationError("cursor must be an integer") from error
    query = (
        select(SharedLink, Conversation)
        .join(Conversation, Conversation.id == SharedLink.conversation_id)
        .where(SharedLink.created_by == principal.user_id, SharedLink.active.is_(True))
        .order_by(SharedLink.id.desc())
    )
    rows: list[tuple[SharedLink, Conversation]] = [(link, conversation) for link, conversation in await db.execute(query)]
    if search:
        needle = search.casefold()
        rows = [(link, conversation) for link, conversation in rows if needle in conversation.title.casefold()]
    page = rows[offset : offset + page_size]
    links = [
        {
            "_id": link.share_id,
            "shareId": link.share_id,
            "conversationId": str(conversation.id),
            "title": conversation.title,
            "createdAt": link.created_at.isoformat(),
            "updatedAt": (link.updated_at or link.created_at).isoformat(),
        }
        for link, conversation in page
    ]
    next_offset = offset + len(page)
    return {"sharedLinks": links, "nextCursor": str(next_offset) if next_offset < len(rows) else None}


@router.get("/share/{share_id}/config")
async def get_shared_config(share_id: str, db: AsyncSessionDep) -> dict[str, Any]:
    row = await db.scalar(select(SharedLink).where(SharedLink.share_id == share_id, SharedLink.active.is_(True)))
    if row is None:
        raise ResourceNotFoundError("Shared link not found")
    await _shared_payload(row, db)
    return {
        "appTitle": settings.APP_NAME or "Nexus",
        "interface": {"modelSelect": False, "presets": False, "memories": False},
        "endpoints": {},
        "shareId": share_id,
    }


@router.post("/share/{conversation_id}", status_code=201)
async def create_shared_link(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    conversation = await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    target = body.get("targetMessageId") or body.get("target_message_id")
    if target is not None:
        message = await ConversationService().get_message(str(target), principal.user_id, db)
        if message.conversation_id != conversation.id:
            raise ValidationError("targetMessageId does not belong to the conversation")
    row = await db.scalar(
        select(SharedLink).where(
            SharedLink.conversation_id == conversation.id,
            SharedLink.created_by == principal.user_id,
            SharedLink.active.is_(True),
        )
    )
    if row is None:
        row = SharedLink(
            conversation_id=conversation.id,
            created_by=principal.user_id,
            target_message_id=str(target) if target is not None else None,
            snapshot_files=bool(body.get("snapshotFiles", False)),
        )
        db.add(row)
    else:
        row.target_message_id = str(target) if target is not None else None
        row.snapshot_files = bool(body.get("snapshotFiles", row.snapshot_files))
        row.revision += 1
    await db.commit()
    await db.refresh(row)
    return await _shared_payload(row, db)


@router.patch("/share/{share_id}")
async def update_shared_link(
    share_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    row = await db.scalar(select(SharedLink).where(SharedLink.share_id == share_id, SharedLink.created_by == principal.user_id))
    if row is None or not row.active:
        raise ResourceNotFoundError("Shared link not found")
    if "targetMessageId" in body:
        target = body.get("targetMessageId")
        if target is not None:
            message = await ConversationService().get_message(str(target), principal.user_id, db)
            if message.conversation_id != row.conversation_id:
                raise ValidationError("targetMessageId does not belong to the conversation")
        row.target_message_id = str(target) if target is not None else None
    if "snapshotFiles" in body:
        row.snapshot_files = bool(body["snapshotFiles"])
    row.revision += 1
    await db.commit()
    await db.refresh(row)
    return await _shared_payload(row, db)


@router.delete("/share/{share_id}")
async def delete_shared_link(share_id: str, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    row = await db.scalar(select(SharedLink).where(SharedLink.share_id == share_id, SharedLink.created_by == principal.user_id))
    if row is None:
        raise ResourceNotFoundError("Shared link not found")
    row.active = False
    row.revision += 1
    await db.commit()
    return {"success": True, "shareId": share_id}


@router.post("/share/{share_id}/fork")
async def fork_shared_link(
    share_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    row = await db.scalar(select(SharedLink).where(SharedLink.share_id == share_id, SharedLink.active.is_(True)))
    if row is None:
        raise ResourceNotFoundError("Shared link not found")
    requested_revision = body.get("shareRevision")
    if requested_revision not in (None, "") and str(requested_revision) != str(row.revision):
        raise ValidationError("Shared link revision has changed")
    payload = await _shared_payload(row, db)
    target_index = body.get("targetMessageIndex")
    if target_index is not None:
        if not isinstance(target_index, int) or target_index < 0:
            raise ValidationError("targetMessageIndex must be a non-negative integer")
        payload["messages"] = payload["messages"][: target_index + 1]
    original = await db.get(Conversation, row.conversation_id)
    if original is None:
        raise ResourceNotFoundError("Shared conversation not found")
    project = await default_project(principal.user_id, db)
    conversation = await ConversationService().create(
        values=ConversationCreate(
            project_id=project.id,
            title=str(payload["title"]),
            agent_id=None,
            provider=original.provider,
        ),
        user_id=principal.user_id,
        db=db,
    )
    copied: list[tuple[dict[str, Any], ConversationMessage]] = []
    for sequence, message in enumerate(payload["messages"], start=1):
        copied_message = ConversationMessage(
            conversation_id=conversation.id,
            sequence=sequence,
            role=str(message.get("role") or ("user" if message.get("isCreatedByUser") else "assistant")),
            content=str(message.get("text") or ""),
            created_by=principal.user_id,
            sender=str(message.get("sender") or "user"),
            is_created_by_user=bool(message.get("isCreatedByUser", False)),
            endpoint=message.get("endpoint"),
            model=message.get("model"),
            artifacts_mode=message.get("artifacts"),
            content_json=json.dumps(message.get("content") or [], ensure_ascii=False),
            attachments_json=json.dumps(message.get("attachments") or [], ensure_ascii=False),
            files_json=json.dumps(message.get("files") or [], ensure_ascii=False),
        )
        db.add(copied_message)
        copied.append((message, copied_message))
    await db.flush()
    id_map = {str(source.get("messageId")): target.message_id for source, target in copied}
    for source, target in copied:
        parent = source.get("parentMessageId")
        target.parent_message_id = id_map.get(str(parent)) if parent else None
    await db.commit()
    return {
        "conversation": conversation_payload(conversation),
        "messages": [message_payload(target) for _, target in copied],
    }


@router.put("/messages/{conversation_id}/{message_id}/feedback")
async def update_feedback(
    conversation_id: IntIdDep,
    message_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    message = await ConversationService().get_message(message_id, principal.user_id, db)
    if message.conversation_id != conversation_id:
        raise ResourceNotFoundError("Message not found")
    feedback = body.get("feedback")
    if feedback is not None:
        if not isinstance(feedback, dict):
            raise ValidationError("feedback must be an object")
        rating = feedback.get("rating")
        tag = feedback.get("tag")
        if rating not in FEEDBACK_TAGS or tag not in FEEDBACK_TAGS[rating]:
            raise ValidationError("feedback rating and tag are incompatible")
        text = feedback.get("text")
        if text is not None and (not isinstance(text, str) or len(text) > 1024):
            raise ValidationError("feedback text is invalid")
        feedback = {"rating": rating, "tag": tag, **({"text": text} if text is not None else {})}
    message.feedback_json = json.dumps(feedback, ensure_ascii=False) if feedback is not None else None
    await db.commit()
    return {"messageId": message.message_id, "conversationId": str(message.conversation_id), "feedback": feedback}


def _trace_record(run: SessionTurn) -> dict[str, Any]:
    started = run.started_at or run.created_at
    finished = run.finished_at
    status = "running" if finished is None else ("ok" if run.status == "succeeded" else "error")
    return {
        "id": f"run:{run.id}",
        "traceId": str(run.id),
        "messageId": run.input_message_id or "",
        "parentId": None,
        "kind": "agent",
        "role": "run",
        "name": run.provider,
        "model": run.provider,
        "startTime": started.isoformat(),
        "endTime": finished.isoformat() if finished else None,
        "status": status,
        "statusMessage": run.error_message,
    }


@router.get("/traces/{conversation_id}/availability")
async def trace_availability(conversation_id: IntIdDep, principal: CurrentPrincipalDep, db: AsyncSessionDep) -> dict[str, Any]:
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    return {"available": True}


@router.get("/traces/{conversation_id}/records")
async def trace_records(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    cursor: str | None = Query(default=None),
) -> dict[str, Any]:
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    offset = 0
    if cursor:
        try:
            offset = max(0, int(cursor))
        except ValueError as error:
            raise ValidationError("cursor must be an integer") from error
    runs = list(
        (
            await db.scalars(
                select(SessionTurn)
                .where(SessionTurn.conversation_id == conversation_id)
                .order_by(SessionTurn.id.desc())
                .offset(offset)
                .limit(50)
            )
        ).all()
    )
    records = [_trace_record(run) for run in runs]
    return {"records": records, "nextCursor": str(offset + len(records)) if len(records) == 50 else None, "sourceId": "runs"}


@router.get("/traces/{conversation_id}/records/{record_id}")
async def trace_record_detail(
    conversation_id: IntIdDep,
    record_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    message: str = Query(default=""),
    source: str | None = Query(default=None),
) -> dict[str, Any]:
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    if not record_id.startswith("run:"):
        raise ResourceNotFoundError("Trace record not found")
    try:
        run_id = int(record_id.removeprefix("run:"))
    except ValueError as error:
        raise ResourceNotFoundError("Trace record not found") from error
    run = await db.scalar(select(SessionTurn).where(SessionTurn.id == run_id, SessionTurn.conversation_id == conversation_id))
    if run is None:
        raise ResourceNotFoundError("Trace record not found")
    return {
        "record": _trace_record(run),
        "contentAvailable": True,
        "metadata": {"value": json.dumps({"runId": run.id}), "truncated": False},
    }
