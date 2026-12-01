"""Permission requests of a turn: asked through the journal, decided through the journal.

When the agent asks to run something, the turn records ``permission_requested``, moves to waiting_user and waits.  The
decision arrives as a ``permission_decision`` event of the same turn, written by the API's command handler after it has
checked who may decide.  The gate then records ``permission_resolved`` with what was decided and puts the turn back to
running.  Cancelling the turn, or no decision within the timeout, cancels the request.  With auto-approve the first allow
option is chosen at once; both events are written all the same.

A decision names its request and an option that request offered.  Anything else is ignored, so a stale or forged decision
cannot select an option the agent never offered.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Sequence
from typing import Any

from acp.schema import PermissionOption, ToolCallUpdate
from sqlalchemy import select

from . import turns
from .journal import SessionFactory, read_events
from .models import SessionTurn
from .recorder import TurnRecorder

DECISION = "permission_decision"
POLL_SECONDS = 1.0
TIMEOUT_SECONDS = 3600.0
ALLOWING = ("allow_once", "allow_always")


class PermissionGate:
    """The permission requests of one turn, asked one at a time."""

    def __init__(
        self,
        recorder: TurnRecorder,
        session_factory: SessionFactory,
        conversation_id: int,
        turn_id: int,
        owner: str,
        *,
        auto_approve: bool = False,
        poll: float = POLL_SECONDS,
        timeout: float = TIMEOUT_SECONDS,
    ) -> None:
        self._recorder = recorder
        self._session_factory = session_factory
        self._conversation_id = conversation_id
        self._turn_id = turn_id
        self._owner = owner
        self._auto_approve = auto_approve
        self._poll = poll
        self._timeout = timeout
        self._asked = 0

    async def ask(self, tool_call: ToolCallUpdate, options: Sequence[PermissionOption]) -> str | None:
        """The id of the option chosen, or None when the request is cancelled."""
        self._asked += 1
        request_id = f"{tool_call.tool_call_id}:{self._asked}"
        shown = {
            "tool_call_id": tool_call.tool_call_id,
            "title": tool_call.title,
            "kind": tool_call.kind,
            "raw_input": tool_call.raw_input,
        }
        payload: dict[str, Any] = {"request_id": request_id, **{k: v for k, v in shown.items() if v is not None}}
        payload["options"] = [{"option_id": o.option_id, "name": o.name, "kind": o.kind} for o in options]
        requested = await self._recorder.note("permission_requested", payload, key=f"permission:{request_id}:requested")
        choice, reason = self._automatic(options), "auto"
        if choice is None:
            choice, reason = await self._wait(request_id, requested.seq, {option.option_id for option in options})
        resolved = {
            "request_id": request_id,
            "option_id": choice,
            "outcome": "selected" if choice is not None else "cancelled",
            "reason": reason,
        }
        await self._recorder.note("permission_resolved", resolved, key=f"permission:{request_id}:resolved")
        return choice

    def _automatic(self, options: Sequence[PermissionOption]) -> str | None:
        if not self._auto_approve:
            return None
        return next((option.option_id for option in options if option.kind in ALLOWING), None)

    async def _wait(self, request_id: str, after_seq: int, offered: set[str]) -> tuple[str | None, str]:
        await self._set_waiting(True)
        try:
            return await self._decision(request_id, after_seq, offered)
        finally:
            await self._set_waiting(False)

    async def _set_waiting(self, waiting: bool) -> None:
        async with self._session_factory() as db:
            await turns.set_waiting(db, self._turn_id, self._owner, waiting)
            await db.commit()

    async def _decision(self, request_id: str, after_seq: int, offered: set[str]) -> tuple[str | None, str]:
        deadline = time.monotonic() + self._timeout
        cursor = after_seq
        while True:
            async with self._session_factory() as db:
                for event in await read_events(db, self._conversation_id, after_seq=cursor, limit=100, turn_id=self._turn_id):
                    cursor = event.seq
                    if event.event_type != DECISION:
                        continue
                    try:
                        decided = json.loads(event.payload_json)
                    except ValueError:
                        continue
                    if isinstance(decided, dict) and decided.get("request_id") == request_id:
                        if decided.get("option_id") in offered:
                            return str(decided["option_id"]), "person"
                cancelled = await db.scalar(select(SessionTurn.cancel_requested).where(SessionTurn.id == self._turn_id))
            if cancelled:
                return None, "cancelled"
            if time.monotonic() >= deadline:
                return None, "timeout"
            await asyncio.sleep(self._poll)
