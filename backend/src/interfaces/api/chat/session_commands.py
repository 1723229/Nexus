"""What a client may tell a conversation over its websocket, and what each command does to the turns and the journal.

Every command carries a client_request_id and is answered with an ack that repeats it, or an error that does.  Writing is
for project owners and editors: a viewer follows a conversation and is refused every command here.  A prompt goes through
the same create_turn as the HTTP route, so the message and its turn are one transaction, a repeated client id stores
nothing twice and a busy conversation refuses it.  A stop is written the way the worker reads it, as the flag on the turn
row.  A permission answer is a journal event of the turn, which the waiting gate reads; the gate only accepts an option the
agent offered, so a forged answer selects nothing.
"""

from __future__ import annotations

import hashlib
from collections.abc import Awaitable, Callable
from typing import Any

from crudauth import Principal
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ....infrastructure.database.session import get_session_factory
from ....modules.common.exceptions import PermissionDeniedError, ResourceNotFoundError
from ....modules.conversation.models import Conversation
from ....modules.session import protocol, turns
from ....modules.session.journal import JournalWriter, NewEvent
from ....modules.session.models import SessionTurn
from ....modules.session.tasks import dispatch_turn
from .common import create_turn

Dispatch = Callable[[int], Awaitable[None]]


class CommandHandler:
    def __init__(self, conversation_id: int, principal: Principal, may_write: bool, dispatch: Dispatch = dispatch_turn) -> None:
        self._id = conversation_id
        self._principal = principal
        self._may_write = may_write
        self._dispatch = dispatch
        self._factory = get_session_factory()

    async def handle(self, command: protocol.Command) -> dict[str, Any]:
        """Carry out one command; what the ack adds to the client_request_id."""
        if not self._may_write:
            raise PermissionDeniedError("Only project owners and editors may send commands")
        if isinstance(command, protocol.Prompt):
            return await self._prompt(command)
        if isinstance(command, protocol.Stop):
            return await self._stop()
        if isinstance(command, protocol.Retry):
            return await self._retry(command)
        if isinstance(command, protocol.PermissionResponse):
            return await self._permission(command)
        return await self._choose(command)

    async def _active(self, db: AsyncSession) -> SessionTurn | None:
        found: SessionTurn | None = await db.scalar(
            select(SessionTurn).where(SessionTurn.conversation_id == self._id, SessionTurn.status.in_(turns.UNFINISHED))
        )
        return found

    async def _prompt(self, command: protocol.Prompt) -> dict[str, Any]:
        body: dict[str, Any] = {
            "conversationId": str(self._id),
            "text": command.text,
            "clientId": command.client_request_id,
        }
        if command.parent_message_id:
            body["parentMessageId"] = command.parent_message_id
        if command.message_id:
            body["messageId"] = command.message_id
        if command.model:
            body["model"] = command.model
        if command.reasoning_effort is not None:
            body["reasoningOverride"] = {"key": "reasoning_effort", "value": command.reasoning_effort}
        async with self._factory() as db:
            message, turn = await create_turn(body, self._principal, db, dispatch=self._dispatch)
            return {"turn_id": turn.id, "message_id": message.message_id}

    async def _stop(self) -> dict[str, Any]:
        async with self._factory() as db:
            turn = await self._active(db)
            if turn is None:
                return {"turn_id": None}
            turn_id = turn.id
            status = await turns.request_cancel(db, turn_id)
            await db.commit()
        return {"turn_id": turn_id, "status": status.value}

    async def _retry(self, command: protocol.Retry) -> dict[str, Any]:
        async with self._factory() as db:
            previous = await db.get(SessionTurn, command.turn_id)
            if previous is None or previous.conversation_id != self._id:
                raise ResourceNotFoundError("Turn not found")
            turn, created = await turns.retry(db, previous.id, idempotency_key=command.client_request_id)
            turn_id = turn.id
            await db.commit()
        if created:
            await self._dispatch(turn_id)
        return {"turn_id": turn_id}

    async def _choose(self, command: protocol.SetModel | protocol.SetReasoningEffort) -> dict[str, Any]:
        async with self._factory() as db:
            conversation = await db.get(Conversation, self._id)
            if conversation is None:
                raise ResourceNotFoundError("Conversation not found")
            if isinstance(command, protocol.SetModel):
                conversation.selected_model = command.value
            else:
                conversation.selected_reasoning_effort = command.value
            await db.commit()
        return {}

    async def _permission(self, command: protocol.PermissionResponse) -> dict[str, Any]:
        async with self._factory() as db:
            turn = await self._active(db)
        if turn is None:
            raise ResourceNotFoundError("No turn is waiting for an answer")
        digest = hashlib.sha256(f"{command.request_id}|{command.option_id}".encode()).hexdigest()
        event = NewEvent(
            event_id=f"decision:{digest}",
            event_type="permission_decision",
            payload={
                "request_id": command.request_id,
                "option_id": command.option_id,
                "decided_by": self._principal.user_id,
            },
            turn_id=turn.id,
        )
        await JournalWriter(self._factory).append(self._id, event)
        return {"turn_id": turn.id}
