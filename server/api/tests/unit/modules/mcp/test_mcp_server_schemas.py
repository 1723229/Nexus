"""The MCP server registry's request schemas: what a definition may hold, and how a patch reads."""

from typing import Any

import pytest
from pydantic import ValidationError

from src.modules.mcp.server_schemas import (
    McpBindingCreate,
    McpServerCreate,
    McpServerUpdate,
)

STDIO: dict[str, Any] = {
    "name": "files",
    "transport": "stdio",
    "command": "npx",
    "args": ["-y", "server"],
    "env": {"TOKEN": "abc"},
}
REMOTE: dict[str, Any] = {
    "name": "search",
    "transport": "http",
    "url": "https://mcp.example.com/api",
    "headers": {"Authorization": "Bearer abc"},
}


def test_a_stdio_server_with_a_command_is_accepted() -> None:
    server = McpServerCreate(**STDIO)

    assert server.scope == "user"
    assert server.enabled is True
    assert server.args == ["-y", "server"]


def test_a_remote_server_with_a_url_is_accepted() -> None:
    server = McpServerCreate(**REMOTE)

    assert server.url == "https://mcp.example.com/api"


@pytest.mark.parametrize("transport", ["http", "sse"])
def test_both_remote_transports_are_accepted(transport: str) -> None:
    assert McpServerCreate(**{**REMOTE, "transport": transport}).transport == transport


@pytest.mark.parametrize("transport", ["shttp", "streamable-http", "websocket", ""])
def test_another_transport_is_refused(transport: str) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**REMOTE, "transport": transport})


@pytest.mark.parametrize(
    "change",
    [
        {"command": None},
        {"url": "https://mcp.example.com"},
        {"headers": {"X-Key": "v"}},
        {"timeout": 30},
    ],
)
def test_a_stdio_server_needs_a_command_and_takes_nothing_remote(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, **change})


@pytest.mark.parametrize(
    "change",
    [
        {"url": None},
        {"command": "npx"},
        {"args": ["-y"]},
        {"env": {"A": "b"}},
    ],
)
def test_a_remote_server_needs_a_url_and_takes_nothing_local(change: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**REMOTE, **change})


@pytest.mark.parametrize("name", ["", "has space", "dot.name", "slash/name", "a" * 101, "émoji"])
def test_a_name_outside_the_pattern_is_refused(name: str) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "name": name})


@pytest.mark.parametrize("name", ["a", "my_server", "my-server-2", "A" * 100])
def test_a_name_inside_the_pattern_is_accepted(name: str) -> None:
    assert McpServerCreate(**{**STDIO, "name": name}).name == name


@pytest.mark.parametrize("command", ["npx -y server", "with space", "", "tab\tinside"])
def test_a_command_with_whitespace_is_refused(command: str) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "command": command})


@pytest.mark.parametrize(
    "url",
    [
        "ftp://mcp.example.com",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://user:pass@mcp.example.com",
        "https://user@mcp.example.com",
        "https:///nohost",
        "not a url",
    ],
)
def test_a_url_that_is_not_plain_http_is_refused(url: str) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**REMOTE, "url": url})


def test_a_url_past_the_limit_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**REMOTE, "url": "https://mcp.example.com/" + "a" * 3000})


@pytest.mark.parametrize("timeout", [0, 0.5, -1, 3601])
def test_a_timeout_outside_one_to_3600_seconds_is_refused(timeout: float) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**REMOTE, "timeout": timeout})


@pytest.mark.parametrize("timeout", [1, 60, 3600])
def test_a_timeout_inside_the_range_is_accepted(timeout: float) -> None:
    assert McpServerCreate(**{**REMOTE, "timeout": timeout}).timeout == timeout


def test_a_project_scope_needs_a_project() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "scope": "project"})


@pytest.mark.parametrize("scope", ["global", "user"])
def test_only_a_project_scope_takes_a_project(scope: str) -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "scope": scope, "project_id": 3})


def test_a_project_scope_with_a_project_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "scope": "project", "project_id": 3})


def test_a_project_id_below_one_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "scope": "project", "project_id": 0})


def test_more_than_64_env_names_are_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "env": {f"K{i}": "v" for i in range(65)}})


def test_64_env_names_are_accepted() -> None:
    assert len(McpServerCreate(**{**STDIO, "env": {f"K{i}": "v" for i in range(64)}}).env) == 64


def test_a_secret_value_past_4096_characters_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "env": {"TOKEN": "x" * 4097}})


def test_a_secret_value_of_4096_characters_is_accepted() -> None:
    assert McpServerCreate(**{**STDIO, "env": {"TOKEN": "x" * 4096}}).env["TOKEN"] == "x" * 4096


def test_an_empty_or_overlong_secret_name_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "env": {"": "v"}})
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "env": {"N" * 129: "v"}})


def test_more_than_64_args_are_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "args": ["a"] * 65})


def test_an_arg_past_2000_characters_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "args": ["a" * 2001]})


def test_text_the_database_cannot_hold_is_refused() -> None:
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "description": "has a \x00 inside"})
    with pytest.raises(ValidationError):
        McpServerCreate(**{**STDIO, "env": {"TOKEN": "lone \ud800 surrogate"}})


def test_the_secrets_do_not_appear_in_the_repr() -> None:
    shown = repr(McpServerCreate(**{**STDIO, "env": {"TOKEN": "sk-live-secret-value"}}))

    assert "sk-live-secret-value" not in shown


def test_an_empty_update_names_no_field() -> None:
    assert McpServerUpdate().model_fields_set == set()


def test_an_update_names_only_what_it_sent() -> None:
    update = McpServerUpdate(description="new")

    assert update.model_fields_set == {"description"}


@pytest.mark.parametrize("field", ["name", "env", "headers"])
def test_an_update_cannot_null_a_field_that_cannot_hold_null(field: str) -> None:
    with pytest.raises(ValidationError):
        McpServerUpdate(**{field: None})


def test_an_update_may_null_a_description() -> None:
    update = McpServerUpdate(description=None)

    assert update.model_fields_set == {"description"}
    assert update.description is None


def test_an_update_env_patch_may_null_one_name() -> None:
    update = McpServerUpdate(env={"OLD": None, "NEW": "v", "KEEP": "*" * 10})

    assert update.env == {"OLD": None, "NEW": "v", "KEEP": "*" * 10}


def test_an_update_has_no_transport() -> None:
    assert "transport" not in McpServerUpdate.model_fields
    with pytest.raises(ValidationError) as error:
        McpServerUpdate.model_validate({"transport": "sse"})
    assert error.value.errors()[0]["type"] == "extra_forbidden"


def test_an_update_url_must_be_plain_http() -> None:
    with pytest.raises(ValidationError):
        McpServerUpdate(url="file:///etc/passwd")


def test_an_update_bounds_its_secret_patch() -> None:
    with pytest.raises(ValidationError):
        McpServerUpdate(env={f"K{i}": "v" for i in range(65)})
    with pytest.raises(ValidationError):
        McpServerUpdate(headers={"X": "x" * 4097})


def test_a_binding_for_a_project_needs_one() -> None:
    with pytest.raises(ValidationError):
        McpBindingCreate(scope="project")
    with pytest.raises(ValidationError):
        McpBindingCreate.model_validate({"scope": "user", "project_id": 2})


def test_a_binding_in_each_scope_is_accepted() -> None:
    assert McpBindingCreate(scope="global").scope == "global"
    assert McpBindingCreate(scope="user").scope == "user"
    with pytest.raises(ValidationError):
        McpBindingCreate.model_validate({"scope": "project", "project_id": 2})
