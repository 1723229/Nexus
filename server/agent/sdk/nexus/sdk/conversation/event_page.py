"""Reading a page of a conversation's event log, in the engine or off the volume.

The API answers history for a conversation whose sandbox is not running by reading the files the engine
wrote, so both sides page and filter with the code here: a page read from disk holds the same items the
engine's own route would have returned for the same request.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from enum import StrEnum

from nexus.sdk.conversation.event_store import (
    UNREADABLE_EVENT_FILE_CODE,
    EventLog,
)
from nexus.sdk.conversation.events_list_base import EventsListBase
from nexus.sdk.event import Event
from nexus.sdk.event.conversation_error import ConversationErrorEvent
from nexus.sdk.logger import get_logger
from pydantic import BaseModel, Field, ValidationError

logger = get_logger(__name__)


class EventSortOrder(StrEnum):
    """Enum for event sorting options."""

    TIMESTAMP = "TIMESTAMP"
    TIMESTAMP_DESC = "TIMESTAMP_DESC"


class EventPage(BaseModel):
    items: list[Event]
    next_page_id: str | None = None
    tail_seq: int | None = Field(
        default=None,
        description="Durable socket cursor for the unfiltered newest page (-1 for an empty log).",
    )


def searchable_event(events: EventsListBase, index: int) -> Event | None:
    """The event at ``index``, or ``None`` for a file that cannot be read.

    A damaged or vanished file must not end a page: the log keeps its stand-in for it, and the page
    skips what it cannot show.
    """
    try:
        event = events[index]
    except (FileNotFoundError, UnicodeDecodeError, ValidationError) as exc:
        logger.warning(
            "Skipping unreadable event at index %d (%s)",
            index,
            type(exc).__name__,
        )
        return None
    if isinstance(event, ConversationErrorEvent) and event.code == UNREADABLE_EVENT_FILE_CODE:
        return None  # the log's stand-in for a damaged file

    return event


def event_matches_body(event: Event, body: str) -> bool:
    """Whether a message event's text contains ``body``, in any case."""
    # Import here to avoid circular imports
    from nexus.sdk.event.llm_convertible.message import MessageEvent
    from nexus.sdk.llm.message import content_to_str

    # Only check MessageEvent instances for body content
    if not isinstance(event, MessageEvent):
        return False

    # Extract text content from the message
    text_parts = content_to_str(event.llm_message.content)

    # Also check extended content if present
    if event.extended_content:
        extended_text_parts = content_to_str(event.extended_content)
        text_parts.extend(extended_text_parts)

    # Also check reasoning content if present
    if event.reasoning_content:
        text_parts.append(event.reasoning_content)

    # Combine all text content and perform case-insensitive substring match
    full_text = " ".join(text_parts).lower()

    return body.lower() in full_text


def event_matches_filters(
    event: Event,
    kind: str | None,
    source: str | None,
    body: str | None,
    timestamp_gte_str: str | None,
    timestamp_lt_str: str | None,
) -> bool:
    """Whether ``event`` matches all of the provided filters."""
    if kind is not None:
        # Accept the bare class name (the wire ``kind`` value, as the route
        # docs and the TypeScript client use) or the fully-qualified path.
        cls = type(event)
        if kind != cls.__name__ and kind != f"{cls.__module__}.{cls.__name__}":
            return False
    if source is not None and event.source != source:
        return False
    if timestamp_gte_str is not None and event.timestamp < timestamp_gte_str:
        return False
    if timestamp_lt_str is not None and event.timestamp >= timestamp_lt_str:
        return False
    # ``body`` is the most expensive filter (deserializes message content),
    # so evaluate it last.
    if body is not None and not event_matches_body(event, body):
        return False

    return True


def search_page(
    events: EventsListBase,
    read: Callable[[EventsListBase, int], Event | None],
    *,
    page_id: str | None = None,
    limit: int = 100,
    kind: str | None = None,
    source: str | None = None,
    body: str | None = None,
    sort_order: EventSortOrder = EventSortOrder.TIMESTAMP,
    timestamp_gte: datetime | None = None,
    timestamp_lt: datetime | None = None,
) -> EventPage:
    """One page of the log, in the given order, stopping at ``limit`` matches.

    ``read`` returns the event at an index or ``None`` when its file cannot be read.

    Performance:
        Events are appended in chronological order and never reordered,
        so the on-disk index order matches the timestamp sort order.
        We exploit that by iterating the underlying ``Sequence`` lazily
        by index (forward for TIMESTAMP, backward for TIMESTAMP_DESC),
        stopping as soon as we have ``limit + 1`` filter matches.

        This turns the search from O(N) disk reads + O(N log N)
        sort into O(limit + skipped) reads with no sort, which is the
        difference between "loads instantly" and "blocks for seconds"
        for long conversations.
    """
    total = len(events)

    # Convert datetime to ISO string for comparison (ISO strings are comparable)
    timestamp_gte_str = timestamp_gte.isoformat() if timestamp_gte else None
    timestamp_lt_str = timestamp_lt.isoformat() if timestamp_lt else None

    reverse = sort_order == EventSortOrder.TIMESTAMP_DESC

    # Resolve page_id to a starting index. Prefer the EventLog's O(1)
    # id-to-index map; fall back to a linear scan for plain sequences
    # (e.g. in tests). An unknown page_id falls back to the natural
    # start of the iteration order, matching prior behavior.
    start_index: int | None = None
    if page_id:
        get_index = getattr(events, "get_index", None)
        if get_index is not None:
            try:
                start_index = get_index(page_id)
            except KeyError:
                start_index = None
        else:
            for i in range(total):
                event = read(events, i)
                if event is not None and event.id == page_id:
                    start_index = i
                    break
    if start_index is None:
        start_index = total - 1 if reverse else 0

    indices: range = range(start_index, -1, -1) if reverse else range(start_index, total)

    items: list[Event] = []
    next_page_id: str | None = None
    for i in indices:
        event = read(events, i)
        if event is None:
            continue
        if not event_matches_filters(event, kind, source, body, timestamp_gte_str, timestamp_lt_str):
            continue
        if len(items) >= limit:
            next_page_id = event.id
            break
        items.append(event)

    tail_seq = None
    filters = (kind, source, body, timestamp_gte, timestamp_lt)
    if reverse and page_id is None and all(f is None for f in filters) and isinstance(events, EventLog):
        # 'total' bounded the iteration, even if more events arrived while
        # reading this page. get_seq preserves holes in a reloaded log.
        tail_seq = events.get_seq(total - 1) if total else -1

    return EventPage(items=items, next_page_id=next_page_id, tail_seq=tail_seq)
