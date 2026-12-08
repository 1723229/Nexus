"""A conversation's history, read off the data volume without starting its sandbox.

Opening an old conversation used to start a container only to read the events the engine had already
written. The events are files the API can read itself, with the engine's own log and paging code, so a
page read here holds what the engine's route would have returned. Nothing is written, and no directory
is made for a conversation that has none.
"""

import asyncio
import errno
import os
import stat
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from nexus.sdk.conversation.event_page import EventSortOrder, search_page, searchable_event
from nexus.sdk.conversation.event_store import UNREADABLE_EVENT_FILE_CODE, EventLog
from nexus.sdk.conversation.persistence_const import EVENTS_DIR
from nexus.sdk.event.conversation_error import ConversationErrorEvent
from nexus.sdk.event.conversation_state import ConversationStateUpdateEvent
from nexus.sdk.event.llm_convertible.message import MessageEvent
from pydantic import ValidationError

from ..model.routing_schemas import EffortSettings
from .exceptions import SandboxHistoryUnavailableError
from .launch import SessionDirs


class EventFiles:
    def __init__(self, directory_fd: int) -> None:
        self.directory_fd = directory_fd

    def list(self, path: str) -> list[str]:
        return [f"{path}/{name}" for name in os.listdir(self.directory_fd)]

    def read(self, path: str) -> str:
        name = path.rsplit("/", 1)[-1]
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=self.directory_fd)
        except OSError as error:
            if error.errno == errno.ELOOP:
                raise FileNotFoundError(name) from error
            raise
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise FileNotFoundError(name)
            with os.fdopen(descriptor, "r", encoding="utf-8", closefd=False) as stream:
                return stream.read()
        finally:
            os.close(descriptor)


@contextmanager
def _event_log(dirs: SessionDirs, conversation_id: str) -> Iterator[EventLog | None]:
    # Pin each directory before opening its child: the sandbox can rename its state while we read it.
    with ExitStack() as descriptors:
        parent = None
        try:
            for path in (dirs.root, "state", "conversations", UUID(conversation_id).hex, EVENTS_DIR):
                parent = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                descriptors.callback(os.close, parent)
        except FileNotFoundError:
            yield None
            return
        assert parent is not None
        yield EventLog(EventFiles(parent), dir_path=EVENTS_DIR)


def _is_empty_draft(dirs: SessionDirs, conversation_id: str) -> bool:
    try:
        with _event_log(dirs, conversation_id) as events:
            if events is None:
                return False
            for event in events:
                if isinstance(event, MessageEvent) and event.source == "user":
                    return False
                if isinstance(event, ConversationErrorEvent) and event.code == UNREADABLE_EVENT_FILE_CODE:
                    return False
    except OSError:
        return False
    return True


async def is_empty_draft(dirs: SessionDirs, conversation_id: str) -> bool:
    """A readable event log with no user message. Startup events do not consume a draft."""
    return await asyncio.to_thread(_is_empty_draft, dirs, conversation_id)


def _read_effort(dirs: SessionDirs, conversation_id: str) -> EffortSettings | None:
    """Read only the last recorded effort state from the stopped sandbox's event log."""
    try:
        with _event_log(dirs, conversation_id) as events:
            if events is None:
                return None
            for event in reversed(events):
                if not isinstance(event, ConversationStateUpdateEvent) or event.key != "agent_state":
                    continue
                state = event.value
                if not isinstance(state, dict) or "acp_available_efforts" not in state:
                    continue
                return EffortSettings.model_validate(
                    {"current_effort": state.get("acp_current_effort"), "available_efforts": state["acp_available_efforts"]}
                )
    except (OSError, ValidationError):
        return None
    return None


async def read_effort(dirs: SessionDirs, conversation_id: str) -> EffortSettings | None:
    return await asyncio.to_thread(_read_effort, dirs, conversation_id)


def _read_page_sync(
    dirs: SessionDirs,
    conversation_id: str,
    *,
    page_id: str | None,
    limit: int,
    kind: str | None,
    source: str | None,
    body: str | None,
    sort_order: EventSortOrder,
    timestamp_gte: datetime | None,
    timestamp_lt: datetime | None,
) -> dict[str, Any] | None:
    try:
        with _event_log(dirs, conversation_id) as events:
            if events is None:
                return None
            page = search_page(
                events,
                searchable_event,
                page_id=page_id,
                limit=limit,
                kind=kind,
                source=source,
                body=body,
                sort_order=sort_order,
                timestamp_gte=timestamp_gte,
                timestamp_lt=timestamp_lt,
            )
    except OSError as error:
        raise SandboxHistoryUnavailableError() from error
    result: dict[str, Any] = {
        "items": [event.model_dump(mode="json", exclude_none=True) for event in page.items],
        "next_page_id": page.next_page_id,
    }
    if page.tail_seq is not None:
        result["tail_seq"] = page.tail_seq

    return result


async def read_history(
    dirs: SessionDirs,
    conversation_id: str,
    *,
    page_id: str | None = None,
    limit: int = 100,
    kind: str | None = None,
    source: str | None = None,
    body: str | None = None,
    sort_order: EventSortOrder = EventSortOrder.TIMESTAMP,
    timestamp_gte: datetime | None = None,
    timestamp_lt: datetime | None = None,
) -> dict[str, Any] | None:
    """One page of the conversation's events as the engine's search route returns it, or ``None``.

    ``None`` means the volume holds no event log for the conversation: it was never started, or its
    data is gone. The files are read in a thread, because a long log is many small reads.
    """
    return await asyncio.to_thread(
        _read_page_sync,
        dirs,
        conversation_id,
        page_id=page_id,
        limit=limit,
        kind=kind,
        source=source,
        body=body,
        sort_order=sort_order,
        timestamp_gte=timestamp_gte,
        timestamp_lt=timestamp_lt,
    )
