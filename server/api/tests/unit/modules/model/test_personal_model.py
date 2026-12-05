"""The model an account chose for an adapter is read from the settings file the engine's own store writes."""

import json
from pathlib import Path
from typing import Any

import pytest
from nexus.agent_server.persistence.store import FileSettingsStore

from src.modules.model.personal import SETTINGS_FILE, credential_from, model_from
from src.modules.model.resolver import resolve


def _written_by_the_engine(directory: Path, server: str, model: str | None) -> None:
    diff: dict[str, Any] = {"agent_kind": "acp", "acp_server": server}
    if model is not None:
        diff["acp_model"] = model

    def apply(settings: Any) -> Any:
        settings.update({"agent_settings_diff": diff})

        return settings

    FileSettingsStore(directory).update(apply)


def test_a_model_chosen_for_the_adapter_is_read(tmp_path: Path):
    _written_by_the_engine(tmp_path, "claude-code", "deepseek-test")

    assert model_from(tmp_path, "claude-code") == "deepseek-test"


def test_a_model_chosen_for_another_adapter_is_not_used(tmp_path: Path):
    _written_by_the_engine(tmp_path, "codex", "gpt-test")

    assert model_from(tmp_path, "claude-code") is None


def test_no_model_chosen_reads_as_none(tmp_path: Path):
    _written_by_the_engine(tmp_path, "claude-code", None)

    assert model_from(tmp_path, "claude-code") is None


def test_no_file_and_a_damaged_file_read_as_none(tmp_path: Path):
    assert model_from(tmp_path, "claude-code") is None

    (tmp_path / SETTINGS_FILE).write_text("{not json", encoding="utf-8")

    assert model_from(tmp_path, "claude-code") is None


@pytest.mark.parametrize(
    "agent",
    [
        {"acp_server": "claude-code", "acp_model": "acp-managed"},
        {"acp_server": "claude-code", "acp_model": "   "},
        {"acp_server": "claude-code", "acp_model": 7},
        {"acp_server": "claude-code", "acp_model": None},
        {"acp_model": "x"},
    ],
)
def test_a_marker_or_a_blank_or_a_wrong_shape_reads_as_none(tmp_path: Path, agent: dict[str, Any]):
    (tmp_path / SETTINGS_FILE).write_text(json.dumps({"agent_settings": agent}), encoding="utf-8")

    assert model_from(tmp_path, "claude-code") is None


def test_the_chosen_model_reaches_what_the_engine_is_given(tmp_path: Path):
    _written_by_the_engine(tmp_path, "codex", "gpt-test")
    own = credential_from(
        "codex", {"OPENAI_API_KEY": "sk-personal", "OPENAI_BASE_URL": "https://example.test/v1"}, model_from(tmp_path, "codex")
    )

    resolved = resolve("codex", own, None)

    assert resolved.model == "gpt-test"
    assert json.loads(resolved.secrets["CODEX_CONFIG"])["model"] == "gpt-test"


def _with_misc(directory: Path, chosen: dict[str, Any], agent: dict[str, Any] | None = None) -> None:
    payload: dict[str, Any] = {"misc_settings": {"model_by_agent": chosen}}
    if agent is not None:
        payload["agent_settings"] = agent
    (directory / SETTINGS_FILE).write_text(json.dumps(payload), encoding="utf-8")


def test_each_adapter_keeps_its_own_model_on_the_model_page(tmp_path: Path):
    _with_misc(tmp_path, {"claude-code": " model-a ", "codex": "model-b"})

    assert model_from(tmp_path, "claude-code") == "model-a"
    assert model_from(tmp_path, "codex") == "model-b"


def test_the_model_page_wins_over_the_older_agent_setting(tmp_path: Path):
    _with_misc(tmp_path, {"claude-code": "new"}, {"acp_server": "claude-code", "acp_model": "old"})

    assert model_from(tmp_path, "claude-code") == "new"


def test_an_adapter_the_model_page_does_not_name_falls_back_to_the_agent_setting(tmp_path: Path):
    _with_misc(tmp_path, {"codex": "gpt"}, {"acp_server": "claude-code", "acp_model": "old"})

    assert model_from(tmp_path, "claude-code") == "old"


@pytest.mark.parametrize("value", ["", "  ", None, 3, "acp-managed"])
def test_a_cleared_model_on_the_model_page_means_the_adapters_own_choice(tmp_path: Path, value: Any):
    _with_misc(tmp_path, {"claude-code": value}, {"acp_server": "claude-code", "acp_model": "old"})

    assert model_from(tmp_path, "claude-code") is None


def test_a_model_page_entry_of_the_wrong_shape_is_ignored(tmp_path: Path):
    (tmp_path / SETTINGS_FILE).write_text(json.dumps({"misc_settings": {"model_by_agent": ["x"]}}), encoding="utf-8")

    assert model_from(tmp_path, "claude-code") is None
