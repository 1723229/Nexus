"""The persistent memory switch is read from the settings file the engine's own store writes."""

import json
from pathlib import Path
from typing import Any

import pytest
from nexus.agent_server.persistence.store import FileSettingsStore

from src.modules.model.personal import SETTINGS_FILE, memory_enabled


def _written_by_the_engine(directory: Path, context: dict[str, Any] | None) -> None:
    diff: dict[str, Any] = {"agent_kind": "acp", "acp_server": "claude-code"}
    if context is not None:
        diff["agent_context"] = context

    def apply(settings: Any) -> Any:
        settings.update({"agent_settings_diff": diff})

        return settings

    FileSettingsStore(directory).update(apply)


def test_a_switch_the_user_turned_on_reads_as_on(tmp_path: Path):
    _written_by_the_engine(tmp_path, {"load_memory": True})

    assert memory_enabled(tmp_path) is True


def test_a_switch_the_user_turned_off_reads_as_off(tmp_path: Path):
    _written_by_the_engine(tmp_path, {"load_memory": False})

    assert memory_enabled(tmp_path) is False


def test_a_switch_the_user_never_touched_reads_as_off(tmp_path: Path):
    _written_by_the_engine(tmp_path, None)

    assert memory_enabled(tmp_path) is False


def test_a_user_with_no_settings_file_reads_as_off(tmp_path: Path):
    assert memory_enabled(tmp_path) is False


def test_a_damaged_settings_file_reads_as_off_and_does_not_raise(tmp_path: Path):
    (tmp_path / SETTINGS_FILE).write_text("{not json", encoding="utf-8")

    assert memory_enabled(tmp_path) is False


@pytest.mark.parametrize(
    "payload",
    [
        [],
        "text",
        {"agent_settings": []},
        {"agent_settings": {"agent_context": "on"}},
        {"agent_settings": {"agent_context": {}}},
        {"agent_settings": {"agent_context": {"load_memory": "true"}}},
        {"agent_settings": {"agent_context": {"load_memory": 1}}},
        {"agent_settings": {"agent_context": {"load_memory": None}}},
        {"agent_context": {"load_memory": True}},
    ],
)
def test_only_a_json_true_at_the_engines_path_turns_memory_on(tmp_path: Path, payload: Any):
    (tmp_path / SETTINGS_FILE).write_text(json.dumps(payload), encoding="utf-8")

    assert memory_enabled(tmp_path) is False


def test_a_hand_written_file_with_the_engines_path_reads_as_on(tmp_path: Path):
    payload = {"agent_settings": {"agent_context": {"load_memory": True}}}
    (tmp_path / SETTINGS_FILE).write_text(json.dumps(payload), encoding="utf-8")

    assert memory_enabled(tmp_path) is True
