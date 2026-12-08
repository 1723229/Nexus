from pathlib import Path
from uuid import uuid4

import pytest
from nexus.sdk.conversation.event_store import EventLog
from nexus.sdk.event import MessageEvent
from nexus.sdk.io import LocalFileStore
from nexus.sdk.llm import Message, TextContent

from src.modules.conversation.exceptions import SandboxHistoryUnavailableError
from src.modules.conversation.history import is_empty_draft, read_history
from src.modules.conversation.launch import session_dirs


def _event(directory: Path, text: str) -> Path:
    event = MessageEvent(source="user", llm_message=Message(role="user", content=[TextContent(text=text)]))
    EventLog(LocalFileStore(str(directory))).append(event)
    return directory / "events" / f"event-00000-{event.id}.json"


async def test_history_reads_regular_files_and_ignores_links_and_nonregular_entries(tmp_path):
    identifier = uuid4()
    dirs = session_dirs(str(tmp_path), str(identifier))
    local = _event(dirs.conversations / identifier.hex, "saved in this conversation")
    other = _event(tmp_path / "separate", "outside this conversation")
    (local.parent / other.name.replace("00000", "00001")).symlink_to(other)
    (local.parent / other.name.replace("00000", "00002")).mkdir()

    page = await read_history(dirs, str(identifier))

    assert page is not None
    assert [item["llm_message"]["content"][0]["text"] for item in page["items"]] == ["saved in this conversation"]
    assert await is_empty_draft(dirs, str(identifier)) is False


@pytest.mark.parametrize("component", ["state", "conversations", "conversation", "events"])
async def test_history_refuses_a_substituted_directory(tmp_path, component):
    identifier = uuid4()
    dirs = session_dirs(str(tmp_path), str(identifier))
    local = _event(dirs.conversations / identifier.hex, "saved in this conversation")
    directory = {
        "state": dirs.state,
        "conversations": dirs.conversations,
        "conversation": local.parent.parent,
        "events": local.parent,
    }[component]
    moved = tmp_path / "separate"
    directory.rename(moved)
    directory.symlink_to(moved, target_is_directory=True)

    with pytest.raises(SandboxHistoryUnavailableError):
        await read_history(dirs, str(identifier))
    assert await is_empty_draft(dirs, str(identifier)) is False
