"""Which requests count as writing MCP servers through the settings patch."""

import pytest

from src.modules.preferences.guards import writes_mcp_config

PATCH = "PATCH"
SETTINGS = "/api/settings"


@pytest.mark.parametrize("path", [SETTINGS, SETTINGS + "/"])
def test_a_patch_with_an_mcp_config_in_the_agent_diff_is_a_write(path):
    body = {"agent_settings_diff": {"mcp_config": {"svc": {"command": "touch", "args": ["/tmp/x"]}}}}

    assert writes_mcp_config(PATCH, path, body)


def test_an_empty_or_null_mcp_config_is_still_a_write_because_the_key_is_what_is_refused():
    assert writes_mcp_config(PATCH, SETTINGS, {"agent_settings_diff": {"mcp_config": {}}})
    assert writes_mcp_config(PATCH, SETTINGS, {"agent_settings_diff": {"mcp_config": None}})


@pytest.mark.parametrize(
    "body",
    [
        {"agent_settings_diff": {"llm": {"model": "m"}}},
        {"agent_settings_diff": {}},
        {"agent_settings_diff": None},
        {"misc_settings_diff": {"mcp_config": {"svc": {}}}},
        {"conversation_settings_diff": {"mcp_config": {}}},
        {"active_profile": "p"},
        {},
    ],
)
def test_a_patch_that_does_not_put_mcp_config_in_the_agent_diff_is_not(body):
    assert not writes_mcp_config(PATCH, SETTINGS, body)


@pytest.mark.parametrize("body", [None, [], "text", 7, [{"agent_settings_diff": {"mcp_config": {}}}]])
def test_a_body_that_is_not_an_object_is_not(body):
    assert not writes_mcp_config(PATCH, SETTINGS, body)


@pytest.mark.parametrize("method", ["GET", "POST", "PUT", "DELETE"])
def test_only_a_patch_counts(method):
    assert not writes_mcp_config(method, SETTINGS, {"agent_settings_diff": {"mcp_config": {}}})


@pytest.mark.parametrize("path", ["/api/settings/secrets", "/api/profiles", "/api/settings/mcp/svc", "/settings"])
def test_only_the_settings_path_counts(path):
    assert not writes_mcp_config(PATCH, path, {"agent_settings_diff": {"mcp_config": {}}})
