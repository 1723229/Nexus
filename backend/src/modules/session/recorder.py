"""What an ACP agent sends during a turn, written to the conversation's event journal.

``TurnRecorder`` feeds each update to the turn normalizer.  A ``Durable`` it returns is appended to the journal under an
event id made of the turn, the attempt and the item, so writing the same thing twice stores it once.  Everything else (an
item opening, a piece of text, an abort) is a transient frame for the sink and is never stored.

The sink is where the turn's output goes besides the journal: a transport that tells subscribers, or nowhere.  A failing
sink does not fail the turn, because the journal is the record and a subscriber that missed a frame reads it.  A journal
write that fails does.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Awaitable, Mapping
from typing import Any, Protocol

from ...infrastructure.acp.normalizer import TurnEnd, TurnNormalizer
from ...infrastructure.acp.security import SecretMasker
from ...infrastructure.acp.stream import Durable, Emission
from .journal import JournalWriter, NewEvent
from .models import SessionEvent

logger = logging.getLogger(__name__)

MAX_EVENT_ID = 96  # the width of the event_id column


class Sink(Protocol):
    async def transient(self, emission: Emission) -> None: ...

    async def committed(self, event: SessionEvent) -> None: ...


class NullSink:
    async def transient(self, emission: Emission) -> None:
        return None

    async def committed(self, event: SessionEvent) -> None:
        return None


def event_id(turn_id: int, attempt: int, key: str) -> str:
    """The id of one event of a turn; a key too long for the column is replaced by its digest."""
    text = f"{turn_id}:{attempt}:{key}"
    if len(text) <= MAX_EVENT_ID:
        return text
    return f"{turn_id}:{attempt}:{hashlib.sha256(key.encode()).hexdigest()}"


async def _safely(call: Awaitable[None]) -> None:
    try:
        await call
    except Exception:
        logger.warning("the sink failed; the journal still holds the event", exc_info=True)


class TurnRecorder:
    """Records one turn.  Calls are serialized, so the events of one update are stored together and in order."""

    def __init__(
        self,
        writer: JournalWriter,
        conversation_id: int,
        turn_id: int,
        masker: SecretMasker,
        sink: Sink | None = None,
    ) -> None:
        self._writer = writer
        self._conversation_id = conversation_id
        self._turn_id = turn_id
        self._masker = masker
        self._sink: Sink = sink or NullSink()
        self._lock = asyncio.Lock()
        self._notes = 0
        self.normalizer = TurnNormalizer(masker)
        self.last_seq: int | None = None

    @property
    def answer_text(self) -> str:
        return self.normalizer.answer_text

    async def update(self, update: Any) -> None:
        async with self._lock:
            await self._emit(self.normalizer.feed(update))

    async def end(self, reason: TurnEnd) -> None:
        """Close the open item and every unfinished tool call; call once, when the turn is over."""
        async with self._lock:
            await self._emit(self.normalizer.end(reason))

    async def new_attempt(self) -> None:
        async with self._lock:
            await self._emit(self.normalizer.new_attempt())

    async def note(self, event_type: str, payload: Mapping[str, Any], *, key: str | None = None) -> SessionEvent:
        """Record an event of the turn that is not an agent update.  The same key stores it once."""
        async with self._lock:
            self._notes += 1
            kept = self._masker.mask_value(dict(payload))
            durable = Durable(event_type, key or f"note:{event_type}:{self._notes}", self.normalizer.attempt, kept)
            return await self._record(durable)

    async def _emit(self, emissions: list[Emission]) -> None:
        for emission in emissions:
            if isinstance(emission, Durable):
                await self._record(emission)
            else:
                await _safely(self._sink.transient(emission))

    async def _record(self, durable: Durable) -> SessionEvent:
        event = NewEvent(
            event_id=event_id(self._turn_id, durable.attempt, durable.key),
            event_type=durable.event_type,
            payload=durable.payload,
            turn_id=self._turn_id,
            attempt_number=durable.attempt,
            item_id=durable.item_id,
            item_kind=durable.item_kind,
        )
        stored = await self._writer.append(self._conversation_id, event)
        self.last_seq = stored.seq
        await _safely(self._sink.committed(stored))
        return stored
