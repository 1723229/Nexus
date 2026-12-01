"""What a turn sends the agent, put together from the user's message.

Rescued from the old run executor (_prompt_data and its use of compose_artifact_prompt).  Changed: the skill catalog
is no longer part of every prompt.  It is a suffix of the first prompt of a session only, because the agent keeps it
in its context afterwards; the caller says whether it is due.  The files the message attached are named, so the agent
knows where to find them.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from ..conversation.models import ConversationMessage
from .artifacts import compose_artifact_prompt
from .attachments import Materialized


@dataclass(frozen=True, slots=True)
class PromptData:
    """What the message asks for: its text, a reasoning choice made for this message, and the artifacts mode."""

    text: str
    reasoning_override: dict[str, Any] | None
    artifacts_mode: str | None

    @property
    def effort(self) -> str | None:
        """The reasoning effort the message asks for; the empty string is a choice too: the agent's own default."""
        if self.reasoning_override is None:
            return None
        value = self.reasoning_override.get("value")
        return None if value is None else str(value)


def prompt_data(message: ConversationMessage) -> PromptData:
    try:
        override = json.loads(message.reasoning_override_json) if message.reasoning_override_json else None
    except json.JSONDecodeError:
        override = None
    return PromptData(message.content, override if isinstance(override, dict) else None, message.artifacts_mode)


def attachments_note(files: Sequence[Materialized]) -> str:
    if not files:
        return ""
    listing = "\n".join(f"- {file.path}" for file in files)
    return "The files attached to this message are in your working directory:\n" + listing


def compose_prompt(data: PromptData, *, files: Sequence[Materialized] = (), suffix: str = "") -> str:
    """Artifact guidance and the request, then the attached files, then the suffix of a session's first prompt."""
    parts = [compose_artifact_prompt(data.text, data.artifacts_mode), attachments_note(files), suffix]
    return "\n\n".join(part for part in parts if part)
