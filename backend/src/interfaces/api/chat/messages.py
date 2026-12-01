"""Sending a prompt and editing a stored user message."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body

from ....infrastructure.auth.deps import CurrentPrincipalDep
from ....infrastructure.dependencies import AsyncSessionDep
from ....modules.common.exceptions import ValidationError
from ....modules.conversation.service import ConversationService
from .common import create_turn, message_payload

router = APIRouter()


@router.post("/turns", status_code=201)
async def send_prompt(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    """Store a prompt and queue the turn that answers it; the turn runs after this answer.

    The same ``clientId`` returns the same message and turn without storing or running anything twice.
    Progress is read from ``GET /conversations/{id}/events``.
    """
    message, turn = await create_turn(body, principal, db)
    return {
        "message": message_payload(message),
        "turn": {
            "id": turn.id,
            "conversationId": str(turn.conversation_id),
            "status": turn.status,
            "attempt": turn.attempt,
        },
    }


@router.patch("/messages/{message_id}")
async def edit_message(
    message_id: str,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    text = body.get("text") or body.get("content")
    if not isinstance(text, str) or not text.strip():
        raise ValidationError("text is required")
    message = await ConversationService().update_message(message_id, text, principal.user_id, db)
    return message_payload(message)
