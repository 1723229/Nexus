"""Which engine routes a user's request may reach through the gateway.

A sandbox serves one conversation, so only routes scoped to that conversation are listed. The
engine's server-wide routes (settings, global bash, file and git, MCP tests) and the ones the API
answers itself (create, list, rename, delete, secrets) are absent, and anything absent is a 404.
A listed route is matched by its shape, never by the name of its parameters.
"""

import re
from dataclasses import dataclass

CONVERSATION = "/api/conversations/{conversation_id}"

READ_METHODS = frozenset({"GET", "HEAD"})

FORWARDED: tuple[tuple[str, str], ...] = (
    ("GET", CONVERSATION),
    ("GET", f"{CONVERSATION}/events"),
    ("POST", f"{CONVERSATION}/events"),
    ("GET", f"{CONVERSATION}/events/count"),
    ("GET", f"{CONVERSATION}/events/search"),
    ("GET", f"{CONVERSATION}/events/{{event_id}}"),
    ("POST", f"{CONVERSATION}/events/respond_to_confirmation"),
    ("POST", f"{CONVERSATION}/run"),
    ("POST", f"{CONVERSATION}/pause"),
    ("POST", f"{CONVERSATION}/interrupt"),
    ("POST", f"{CONVERSATION}/switch_acp_model"),
    ("POST", f"{CONVERSATION}/switch_acp_effort"),
    ("POST", f"{CONVERSATION}/condense"),
    ("POST", f"{CONVERSATION}/bash/execute_bash_command"),
    ("POST", f"{CONVERSATION}/bash/start_bash_command"),
    ("POST", f"{CONVERSATION}/bash/bash_commands/{{command_id}}/stop"),
    ("GET", f"{CONVERSATION}/bash/bash_events/"),
    ("GET", f"{CONVERSATION}/bash/bash_events/search"),
    ("GET", f"{CONVERSATION}/bash/bash_events/{{event_id}}"),
    ("GET", f"{CONVERSATION}/file/list"),
    ("GET", f"{CONVERSATION}/file/download-trajectory/{{trajectory_id}}"),
    ("GET", f"{CONVERSATION}/workspace/{{file_path}}"),
    ("GET", f"{CONVERSATION}/file/archive"),
    ("GET", f"{CONVERSATION}/file/download"),
    ("POST", f"{CONVERSATION}/file/upload"),
    ("POST", f"{CONVERSATION}/file/create_directory"),
    ("GET", f"{CONVERSATION}/git/changes"),
    ("GET", f"{CONVERSATION}/git/commits"),
    ("GET", f"{CONVERSATION}/git/commits/{{sha}}/changes"),
    ("GET", f"{CONVERSATION}/git/diff"),
)
"""Method and path shape of every engine route a signed-in member may reach."""

SESSION_SOCKET = "/sockets/session/{conversation_id}"

UUID_SHAPE = "[0-9a-fA-F]{32}|[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
"""The engine types a conversation id as a UUID, so ``search`` and ``count`` can never stand for one."""


@dataclass(frozen=True)
class Matched:
    """A request the gateway may forward."""

    conversation_id: str
    mutates: bool
    wakes_runtime: bool


def _compile(template: str) -> re.Pattern[str]:
    parts = []
    for part in template.split("/"):
        if part == "{conversation_id}":
            parts.append(f"(?P<conversation_id>{UUID_SHAPE})")
        elif part == "{trajectory_id}":
            parts.append(f"(?P<trajectory_id>{UUID_SHAPE})")
        elif part == "{file_path}":
            parts.append("(?P<file_path>.+)")
        elif part.startswith("{") and part.endswith("}"):
            parts.append(f"(?P<{part[1:-1]}>[^/]+)")
        else:
            parts.append(re.escape(part))

    return re.compile("/".join(parts))


_WAKE_ON_POST = {f"{CONVERSATION}/events", f"{CONVERSATION}/file/upload"}
_ROUTES = tuple((method, _compile(template), method == "POST" and template in _WAKE_ON_POST) for method, template in FORWARDED)
_SOCKET = _compile(SESSION_SOCKET)


def _plain(groups: dict[str, str]) -> bool:
    """No parameter is a dot segment, which a client could use to climb out of the route."""
    if "trajectory_id" in groups and groups["trajectory_id"].lower().replace("-", "") != groups[
        "conversation_id"
    ].lower().replace("-", ""):
        return False
    if file_path := groups.get("file_path"):
        if "\\" in file_path or any(part in {"", ".", "..", ".git"} for part in file_path.split("/")):
            return False
    return all(value not in {".", ".."} for value in groups.values())


def match(method: str, path: str) -> Matched | None:
    """The conversation a request is for, when the gateway may forward it; else ``None``."""
    verb = method.upper()
    for allowed, pattern, wakes_runtime in _ROUTES:
        if allowed != verb:
            continue

        found = pattern.fullmatch(path)
        if found is not None and _plain(found.groupdict()):
            return Matched(found.group("conversation_id"), verb not in READ_METHODS, wakes_runtime)

    return None


def match_socket(path: str) -> str | None:
    """The conversation of the one WebSocket route the gateway bridges, or ``None``."""
    found = _SOCKET.fullmatch(path)
    if found is None or not _plain(found.groupdict()):
        return None

    return found.group("conversation_id")
