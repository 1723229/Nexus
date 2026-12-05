"""The gateway forwards the conversation-scoped routes of the engine and nothing else."""

import re

import pytest

from src.modules.gateway.allowlist import FORWARDED, READ_METHODS, match, match_socket

CONVERSATION_ID = "0e851eab6fe34f898d5a8a695b788bcd"


def _concrete(template: str) -> str:
    """The template with a value in each parameter: the conversation's id, and a plain word for the rest."""
    return re.sub(
        r"\{(\w+)\}",
        lambda found: CONVERSATION_ID if found.group(1) in {"conversation_id", "trajectory_id"} else "x1",
        template,
    )


@pytest.mark.parametrize(("method", "template"), FORWARDED)
def test_every_listed_route_is_forwarded_for_its_conversation(method: str, template: str):
    matched = match(method, _concrete(template))

    assert matched is not None
    assert matched.conversation_id == CONVERSATION_ID
    assert matched.mutates == (method not in READ_METHODS)
    assert matched.wakes_runtime == (
        method == "POST"
        and template in {"/api/conversations/{conversation_id}/events", "/api/conversations/{conversation_id}/file/upload"}
    )


def _shape(template: str) -> re.Pattern[str]:
    """The template as a pattern built here, so the check does not lean on the matcher it checks."""
    return re.compile("/".join("[^/]+" if part.startswith("{") else re.escape(part) for part in template.split("/")))


@pytest.mark.parametrize(("method", "template"), FORWARDED)
def test_a_listed_path_answers_only_to_the_methods_the_list_gives_its_shape(method: str, template: str):
    path = _concrete(template)

    for verb in ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"):
        listed = any(allowed == verb and _shape(other).fullmatch(path) for allowed, other in FORWARDED)

        assert (match(verb, path) is not None) == listed, (verb, path)


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/api/conversations"),
        ("POST", "/api/conversations"),
        ("GET", "/api/conversations/search"),
        ("GET", "/api/conversations/count"),
        ("DELETE", f"/api/conversations/{CONVERSATION_ID}"),
        ("PATCH", f"/api/conversations/{CONVERSATION_ID}"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/secrets"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/fork"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/mcp"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/load_plugin"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/switch_llm"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/switch_profile"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/runtime/reprovision"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/confirmation_policy"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/security_analyzer"),
        ("POST", f"/api/conversations/{CONVERSATION_ID}/children"),
        ("GET", "/api/settings"),
        ("PUT", "/api/settings/secrets"),
        ("POST", "/api/mcp/test"),
        ("POST", "/api/bash/execute_bash_command"),
        ("POST", "/api/bash/start_bash_command"),
        ("GET", "/api/file/download"),
        ("GET", "/api/file/home"),
        ("GET", "/api/git/changes"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/git/changes"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/git/commits"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/git/commits/abc123/changes"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/git/diff"),
        ("POST", "/api/init"),
        ("GET", "/server_info"),
        ("GET", "/openapi.json"),
        ("GET", "/docs"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/events/x1/extra"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/"),
        ("GET", f"/api/conversations/{CONVERSATION_ID}/events/"),
        ("GET", f"/prefix/api/conversations/{CONVERSATION_ID}/events"),
        ("PUT", f"/api/conversations/{CONVERSATION_ID}/events"),
        ("DELETE", f"/api/conversations/{CONVERSATION_ID}/bash/bash_events"),
    ],
)
def test_a_route_the_engine_has_but_the_gateway_does_not_list_is_refused(method: str, path: str):
    assert match(method, path) is None


@pytest.mark.parametrize("segment", [".", ".."])
def test_a_dot_segment_never_stands_for_the_conversation(segment: str):
    assert match("GET", f"/api/conversations/{segment}/events") is None
    assert match("POST", f"/api/conversations/{segment}/run") is None
    assert match_socket(f"/sockets/session/{segment}") is None


def test_a_dot_segment_in_another_parameter_is_refused_too():
    assert match("GET", f"/api/conversations/{CONVERSATION_ID}/events/..") is None
    assert match("GET", f"/api/conversations/{CONVERSATION_ID}/bash/bash_events/..") is None


def test_the_method_is_read_case_insensitively():
    matched = match("post", f"/api/conversations/{CONVERSATION_ID}/run")

    assert matched is not None
    assert matched.mutates is True


def test_a_read_does_not_mutate_and_a_write_does():
    read = match("GET", f"/api/conversations/{CONVERSATION_ID}/events")
    write = match("POST", f"/api/conversations/{CONVERSATION_ID}/events")

    assert read is not None and read.mutates is False
    assert write is not None and write.mutates is True


def test_nothing_listed_reaches_a_route_that_carries_credentials_or_changes_the_launch():
    forbidden = ("secrets", "mcp", "plugin", "hook", "fork", "reprovision", "switch_llm", "switch_profile", "settings")

    for _, template in FORWARDED:
        assert not any(word in template for word in forbidden), template


def test_every_listed_route_is_scoped_to_one_conversation():
    for _, template in FORWARDED:
        assert template.startswith("/api/conversations/{conversation_id}"), template


def test_the_list_holds_no_route_twice():
    assert len(set(FORWARDED)) == len(FORWARDED)


def test_the_session_socket_is_bridged_and_the_legacy_sockets_are_not():
    assert match_socket(f"/sockets/session/{CONVERSATION_ID}") == CONVERSATION_ID
    assert match_socket(f"/sockets/events/{CONVERSATION_ID}") is None
    assert match_socket("/sockets/bash-events") is None
    assert match_socket(f"/sockets/session/{CONVERSATION_ID}/extra") is None
    assert match_socket("/sockets/session/") is None
    assert match_socket("/sockets/session") is None


def test_a_conversation_id_is_a_uuid_in_either_spelling():
    dashed = "0e851eab-6fe3-4f89-8f87-0e2df18cd102"
    matched = match("GET", f"/api/conversations/{dashed}/events")

    assert matched is not None
    assert matched.conversation_id == dashed
    assert match_socket(f"/sockets/session/{dashed}") == dashed


@pytest.mark.parametrize(
    "name",
    [
        "search",
        "count",
        "c0ffee",
        "0e851eab6fe34f898d5a8a695b788bc",
        "0e851eab6fe34f898d5a8a695b788bcdd",
        "zz851eab6fe34f898d5a8a695b788bcd",
    ],
)
def test_a_segment_that_is_not_a_uuid_never_stands_for_a_conversation(name: str):
    assert match("GET", f"/api/conversations/{name}") is None
    assert match("POST", f"/api/conversations/{name}/run") is None
    assert match_socket(f"/sockets/session/{name}") is None


def test_workspace_and_trajectory_are_bound_to_one_conversation():
    prefix = f"/api/conversations/{CONVERSATION_ID}"
    assert match("GET", f"{prefix}/workspace/nested/report #1.html")
    for path in ["../events", "folder/../file", ".git/config", "a//b", r"a\b"]:
        assert match("GET", f"{prefix}/workspace/{path}") is None
    assert match("GET", f"{prefix}/file/download-trajectory/{'0' * 32}") is None
