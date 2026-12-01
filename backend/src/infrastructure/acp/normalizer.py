"""Turn ACP ``session/update`` notifications into the events and stream frames of one turn.

What the pinned dsh really sends decides the shape (probes in the plan, section 0.1): whole-text chunks where reasoning
and answer share a ``messageId``, tool calls whose ``kind`` is always ``other`` with the tool name in ``title``,
``rawInput`` on the first frame only, and no diff content for file edits.  So an item is identified by its kind and
``messageId`` together, a tool is classified by name before ``kind``, and a tool's state is merged across its frames.

``feed`` takes one update and returns what to emit; ``end`` closes whatever is still open.  Nothing here touches the
database: the caller turns each ``Durable`` into a journal write with a turn id and an event id derived from its
attempt and key, and publishes the other emissions as transient frames.  Every string that leaves passes the secret
masker, and long text is cut.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from .security import SecretMasker
from .stream import Durable, Emission, Kind, OpenItem

MAX_TEXT_CHARS = 20_000
MCP_DELIMITER = "_mcp_"
TERMINAL_STATUSES = frozenset({"completed", "failed"})
SHELL_TOOLS = frozenset({"pwsh", "powershell", "bash", "sh", "zsh", "cmd", "shell", "execute", "terminal"})
FILE_TOOLS = frozenset({"write", "edit", "multiedit", "apply_patch", "patch", "create", "delete", "move"})

TurnEnd = Literal["completed", "cancelled", "failed"]


def tool_category(name: str | None, title: str | None, kind: str | None) -> str:
    """``terminal``, ``file_change``, ``mcp`` or ``tool``; the tool name decides first, the ACP kind second."""
    label = (name or title or "").strip().lower()
    if MCP_DELIMITER in label:
        return "mcp"
    if label in SHELL_TOOLS:
        return "terminal"
    if label in FILE_TOOLS:
        return "file_change"
    if kind == "execute":
        return "terminal"
    if kind in ("edit", "delete", "move"):
        return "file_change"
    return "tool"


def _mint() -> str:
    return uuid.uuid4().hex


def _dump(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(by_alias=True, exclude_none=True, mode="json")
    return value


def _clip(value: Any) -> Any:
    if isinstance(value, str):
        extra = len(value) - MAX_TEXT_CHARS
        return value if extra <= 0 else f"{value[:MAX_TEXT_CHARS]}\n[truncated {extra} characters]"
    if isinstance(value, dict):
        return {key: _clip(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clip(item) for item in value]
    return value


@dataclass(slots=True)
class _Tool:
    tool_call_id: str
    fields: dict[str, Any]
    finished: bool = False


class TurnNormalizer:
    """State of one turn: the open text item, the tool calls seen so far, the last usage and the attempt number."""

    def __init__(self, masker: SecretMasker, new_id: Callable[[], str] = _mint) -> None:
        self._masker = masker
        self._new_id = new_id
        self._attempt = 1
        self._open: OpenItem | None = None
        self._tools: dict[str, _Tool] = {}
        self._usage: dict[str, Any] | None = None
        self._answer: list[str] = []
        self._counter = 0

    @property
    def attempt(self) -> int:
        return self._attempt

    @property
    def answer_text(self) -> str:
        """The assistant text of the current attempt that has been committed; complete once ``end`` has run."""
        return "\n\n".join(self._answer)

    def feed(self, update: Any) -> list[Emission]:
        kind = getattr(update, "session_update", None)
        if kind == "agent_message_chunk":
            return self._chunk("text", update)
        if kind == "agent_thought_chunk":
            return self._chunk("reasoning", update)
        if kind in ("tool_call", "tool_call_update"):
            return self._tool(update)
        if kind == "usage_update":
            self._usage = {"used": update.used, "size": update.size}
            if update.cost is not None:
                self._usage["cost"] = {"amount": update.cost.amount, "currency": update.cost.currency}
            return []
        if kind == "user_message_chunk":
            return []  # a replayed prompt; the user's message is stored already
        if kind == "config_option_update":
            options = [_dump(option) for option in update.config_options or []]
            return [self._event("config_changed", {"config_options": self._clean(options)})]
        return [self._event("raw", {"update_type": str(kind), "update": self._clean(_dump(update))})]

    def end(self, reason: TurnEnd) -> list[Emission]:
        """Close the open item and every tool call that never finished, then record the last usage."""
        out = self._close_open(complete=reason == "completed")
        out += self._finish_tools(reason)
        if self._usage is not None:
            out.append(Durable("usage", "usage", self._attempt, self._usage))
            self._usage = None
        return out

    def new_attempt(self) -> list[Emission]:
        """A retry re-runs the prompt: what the old attempt left open is dropped, and later items carry a higher attempt."""
        out: list[Emission] = []
        if self._open is not None:
            out += self._open.abort("retry")
            self._open = None
        out += self._finish_tools("retry")
        self._answer.clear()
        self._attempt += 1
        return out

    def _clean(self, value: Any) -> Any:
        return _clip(self._masker.mask_value(value))

    def _event(self, event_type: str, payload: dict[str, Any]) -> Durable:
        self._counter += 1
        return Durable(event_type, f"{event_type}:{self._counter}", self._attempt, payload)

    def _chunk(self, kind: Kind, update: Any) -> list[Emission]:
        content = update.content
        if getattr(content, "type", None) != "text":
            # Only text is streamed; the bytes of an image or audio block stay out of the log.
            payload = {"update_type": update.session_update, "content_type": getattr(content, "type", None)}
            return [self._event("raw", payload)]
        if not content.text:
            return []
        message_id = update.message_id
        out: list[Emission] = []
        if self._open is not None and (self._open.kind, self._open.message_id) != (kind, message_id):
            out += self._close_open(complete=True)
        if self._open is None:
            self._open = OpenItem(self._new_id(), kind, message_id, self._attempt, self._masker.stream())
            out.append(self._open.started())
        out += self._open.feed(content.text)
        return out

    def _close_open(self, complete: bool) -> list[Emission]:
        item, self._open = self._open, None
        if item is None:
            return []
        out = item.close(complete)
        for emission in out:
            if isinstance(emission, Durable) and emission.event_type == "assistant_text":
                self._answer.append(emission.payload["text"])
        return out

    def _tool_fields(self, update: Any) -> dict[str, Any]:
        content = [_dump(block) for block in update.content] if update.content is not None else None
        locations = [_dump(item) for item in update.locations] if update.locations is not None else None
        fields = {
            "name": update.name,
            "title": update.title,
            "kind": update.kind,
            "status": update.status,
            "raw_input": update.raw_input,
            "raw_output": update.raw_output,
            "content": content,
            "locations": locations,
        }
        return {key: self._clean(value) for key, value in fields.items() if value is not None}

    def _tool(self, update: Any) -> list[Emission]:
        """A tool call's first frame opens it; later frames are merged and only the finishing one is emitted."""
        tool_id = update.tool_call_id
        fields = self._tool_fields(update)
        tool = self._tools.get(tool_id)
        if tool is None:
            out = self._close_open(complete=True)  # the text said before a tool call comes before it in the log
            tool = self._tools[tool_id] = _Tool(tool_id, {"status": "pending", **fields})
            phase = "finished" if tool.fields["status"] in TERMINAL_STATUSES else "started"
            tool.finished = phase == "finished"
            return [*out, self._tool_event(tool, phase)]
        if tool.finished:
            return []
        tool.fields.update(fields)
        if tool.fields["status"] not in TERMINAL_STATUSES:
            return []
        tool.finished = True
        return [self._tool_event(tool, "finished")]

    def _tool_event(self, tool: _Tool, phase: str) -> Durable:
        fields = tool.fields
        category = tool_category(fields.get("name"), fields.get("title"), fields.get("kind"))
        payload = {"tool_call_id": tool.tool_call_id, "category": category, **fields}
        return Durable("tool_call", f"{tool.tool_call_id}:{phase}", self._attempt, payload, tool.tool_call_id, "tool_call")

    def _finish_tools(self, reason: str) -> list[Emission]:
        """Close every tool call without a final status: completed when the turn ended well, failed otherwise."""
        status = "completed" if reason == "completed" else "failed"
        out: list[Emission] = []
        for tool in self._tools.values():
            if tool.finished:
                continue
            tool.finished = True
            tool.fields["status"] = status
            if status == "failed":
                tool.fields["interrupted"] = reason
            out.append(self._tool_event(tool, "finished"))
        self._tools.clear()
        return out
