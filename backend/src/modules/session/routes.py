"""The durable session events of a conversation over REST: the history a client reads before it follows the live stream.

Only durable events are stored, so this is the whole record.  With ``after_seq`` the page runs forward from it; without
it the page is the newest ``limit`` events below ``before_seq`` (or the newest overall), oldest first.  ``has_more``
says whether the page stopped short of the history in the direction it was read.  Access is the conversation's: whoever
may read the conversation may read its events.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Query

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import IntIdDep
from ..conversation.service import ConversationService
from .journal import read_events
from .models import SessionEvent

router = APIRouter(tags=["Session"])

MAX_PAGE = 500


def _event(row: SessionEvent) -> dict[str, Any]:
    try:
        payload = json.loads(row.payload_json)
    except ValueError:
        payload = None  # one damaged row costs its own payload, never the page
    return {
        "seq": row.seq,
        "event_id": row.event_id,
        "event_type": row.event_type,
        "turn_id": row.turn_id,
        "attempt_number": row.attempt_number,
        "item_id": row.item_id,
        "item_kind": row.item_kind,
        "schema_version": row.schema_version,
        "payload": payload,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@router.get("/{conversation_id}/events")
async def list_events(
    conversation_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    after_seq: int | None = Query(default=None, ge=0),
    before_seq: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=MAX_PAGE),
    turn_id: int | None = Query(default=None, ge=1),
) -> dict[str, Any]:
    await ConversationService().get_for_user(conversation_id, principal.user_id, db)
    rows = await read_events(db, conversation_id, after_seq=after_seq, before_seq=before_seq, limit=limit + 1, turn_id=turn_id)
    has_more = len(rows) > limit
    if after_seq is not None:
        page = rows[:limit]
    else:
        page = rows[1:] if has_more else rows  # the extra row is the oldest one
    return {
        "events": [_event(row) for row in page],
        "before_seq": page[0].seq if page else before_seq,
        "after_seq": page[-1].seq if page else after_seq,
        "has_more": has_more,
    }
