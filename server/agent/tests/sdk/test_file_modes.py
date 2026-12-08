"""Which files the engine's stores make readable beyond their owner, on a real filesystem.

The event log is the one thing the platform reads while a sandbox is stopped, through the sandbox's group. Every
other file the store writes holds settings, credentials or metadata and keeps its owner-only mode.
"""

import os
import stat
from pathlib import Path

import pytest
from nexus.sdk.conversation.event_store import EVENT_FILE_MODE, EventLog
from nexus.sdk.event import MessageEvent
from nexus.sdk.io import LocalFileStore
from nexus.sdk.io.memory import InMemoryFileStore
from nexus.sdk.llm import Message, TextContent


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def _event(text: str) -> MessageEvent:
    return MessageEvent(source="user", llm_message=Message(role="user", content=[TextContent(text=text)]))


@pytest.fixture(autouse=True)
def _wide_umask():
    """A umask that would let anything through, so only an explicit mode keeps a file narrow."""
    before = os.umask(0o000)
    yield
    os.umask(before)


def test_an_event_file_is_readable_by_the_group_and_by_nobody_else(tmp_path: Path):
    log = EventLog(LocalFileStore(str(tmp_path)))

    log.append(_event("hello"))

    (path,) = sorted((tmp_path / "events").glob("event-*.json"))
    assert _mode(path) == EVENT_FILE_MODE == 0o640
    assert not _mode(path) & stat.S_IRWXO


def test_every_event_of_a_long_log_has_the_same_mode(tmp_path: Path):
    log = EventLog(LocalFileStore(str(tmp_path)))

    for index in range(25):
        log.append(_event(f"message {index}"))

    modes = {_mode(path) for path in (tmp_path / "events").glob("event-*.json")}
    assert modes == {0o640}


def test_a_reopened_log_writes_its_next_event_with_the_same_mode(tmp_path: Path):
    EventLog(LocalFileStore(str(tmp_path))).append(_event("before"))

    reopened = EventLog(LocalFileStore(str(tmp_path)))
    reopened.append(_event("after"))

    modes = {_mode(path) for path in (tmp_path / "events").glob("event-*.json")}
    assert len(list((tmp_path / "events").glob("event-*.json"))) == 2
    assert modes == {0o640}


def test_a_file_written_without_a_mode_stays_owner_only(tmp_path: Path):
    store = LocalFileStore(str(tmp_path))

    store.write("settings.json", '{"api_key": "secret"}')

    assert _mode(tmp_path / "settings.json") == 0o600


def test_a_mode_is_applied_only_to_the_file_it_was_given_for(tmp_path: Path):
    store = LocalFileStore(str(tmp_path))

    store.write_with_mode("shared.json", "{}", 0o640)
    store.write("private.json", "{}")

    assert _mode(tmp_path / "shared.json") == 0o640
    assert _mode(tmp_path / "private.json") == 0o600


def test_rewriting_a_file_replaces_its_mode_with_the_new_one(tmp_path: Path):
    store = LocalFileStore(str(tmp_path))
    store.write_with_mode("f.json", "{}", 0o640)

    store.write("f.json", "{}")

    assert _mode(tmp_path / "f.json") == 0o600


def test_the_length_marker_stays_owner_only_and_the_lock_file_holds_nothing(tmp_path: Path):
    log = EventLog(LocalFileStore(str(tmp_path)))
    log.append(_event("x"))

    markers = list((tmp_path / "events").glob(".eventlog-len-*.marker"))
    lock = tmp_path / "events" / ".eventlog.lock"

    assert [_mode(path) for path in markers] == [0o600]
    assert lock.stat().st_size == 0


def test_a_group_reader_reads_back_exactly_what_was_written(tmp_path: Path):
    log = EventLog(LocalFileStore(str(tmp_path)))
    log.append(_event("round trip"))

    reread = EventLog(LocalFileStore(str(tmp_path)))

    assert [event.llm_message.content[0].text for event in reread] == ["round trip"]


def test_a_legacy_two_argument_store_can_still_append_and_load():
    class Legacy(InMemoryFileStore):
        def write(self, path: str, contents: str | bytes) -> None:
            super().write(path, contents)

    store = Legacy()
    event = _event("custom store")
    EventLog(store).append(event)
    assert EventLog(store)[0] == event


def test_permission_aware_writes_do_not_bypass_a_legacy_local_override(tmp_path):
    class LocalOverride(LocalFileStore):
        written: list[str] = []

        def write(self, path: str, contents: str | bytes) -> None:
            self.written.append(path)
            super().write(path, contents)

    store = LocalOverride(str(tmp_path))
    EventLog(store).append(_event("custom disk store"))
    (path,) = list((tmp_path / "events").glob("event-*.json"))
    assert any(name.endswith(path.name) for name in store.written)
    assert _mode(path) == 0o600
