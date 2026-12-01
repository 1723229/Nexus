"""Stream items: one piece of assistant text or reasoning, from its first chunk to its end.

Ported from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/stream_context.py.  Kept: the id is
minted before the first token, so the durable event that ends an item carries the id the client already has; an item
that was opened ends exactly once, as a durable event or as an abort; a retry starts a higher attempt.  Changed: nothing
is called back.  An item returns what to emit, and claim, commit and next_item collapse into ``close``, because the
durable event is built here.

Text is masked per item with a stream mask, so a secret split across two chunks is held back until it is known not to
be one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from .security import StreamMask

Kind = Literal["text", "reasoning"]
EVENT_TYPES = {"text": "assistant_text", "reasoning": "assistant_reasoning"}


@dataclass(frozen=True, slots=True)
class ItemStarted:
    """A text or reasoning item has opened.  Transient."""

    item_id: str
    kind: str
    attempt: int


@dataclass(frozen=True, slots=True)
class Delta:
    """One masked piece of an open item; ``order`` counts from 0 within the item and attempt.  Transient."""

    item_id: str
    kind: str
    attempt: int
    order: int
    content: str


@dataclass(frozen=True, slots=True)
class ItemAborted:
    """An opened item ended without a durable event.  Transient."""

    item_id: str
    attempt: int
    reason: str


@dataclass(frozen=True, slots=True)
class Durable:
    """An event for the journal.  ``key`` is unique within a turn attempt, so the caller can derive a stable event id."""

    event_type: str
    key: str
    attempt: int
    payload: dict[str, Any]
    item_id: str | None = None
    item_kind: str | None = None


Emission = ItemStarted | Delta | ItemAborted | Durable


class OpenItem:
    """A text or reasoning item between its first chunk and its end."""

    def __init__(self, item_id: str, kind: Kind, message_id: str | None, attempt: int, mask: StreamMask) -> None:
        self.item_id = item_id
        self.kind: Kind = kind
        self.message_id = message_id
        self._attempt = attempt
        self._mask = mask
        self._parts: list[str] = []
        self._order = 0

    def started(self) -> ItemStarted:
        return ItemStarted(self.item_id, self.kind, self._attempt)

    def feed(self, text: str) -> list[Emission]:
        released = self._mask.feed(text)
        return [self._delta(released)] if released else []

    def close(self, complete: bool) -> list[Emission]:
        """End the item: the held-back tail is released, then the text is committed as a durable event.

        ``complete`` is False when the turn was cut short, so the text is what had arrived by then.  An item that
        produced no text at all ends as an abort instead.
        """
        out: list[Emission] = []
        tail = self._mask.flush()
        if tail:
            out.append(self._delta(tail))
        text = "".join(self._parts)
        if not text:
            out.append(ItemAborted(self.item_id, self._attempt, "empty"))
            return out
        payload = {"text": text, "message_id": self.message_id, "complete": complete}
        out.append(Durable(EVENT_TYPES[self.kind], f"{self.item_id}:end", self._attempt, payload, self.item_id, self.kind))
        return out

    def abort(self, reason: str) -> list[Emission]:
        """Drop the item without a durable event, for an attempt that is being replaced."""
        return [ItemAborted(self.item_id, self._attempt, reason)]

    def _delta(self, content: str) -> Delta:
        self._parts.append(content)
        order, self._order = self._order, self._order + 1
        return Delta(self.item_id, self.kind, self._attempt, order, content)
