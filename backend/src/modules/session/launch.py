"""What a turn needs before its agent starts, read once from the database and the configuration.

The conversation, the message to answer, the skills and MCP servers to give, the environment of the agent process, the
workspace and the command that starts the agent.  Whatever makes the turn impossible is a LaunchError with the code the turn
ends with, so nothing half started is left behind.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ...infrastructure.acp.providers import ProviderRegistry
from ...infrastructure.acp.workspace import LocalWorkspace
from ..conversation.models import Conversation, ConversationMessage
from .injection import Injection, load_injection
from .models import SessionTurn
from .provider_env import ProviderEnv, ProviderEnvError, provider_env


class LaunchError(RuntimeError):
    """A turn that cannot start; ``code`` is what the turn ends with."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class Launch:
    conversation: Conversation
    message: ConversationMessage
    injection: Injection
    env: ProviderEnv
    workspace: LocalWorkspace
    argv: tuple[str, ...]


async def load_launch(db: AsyncSession, turn: SessionTurn, registry: ProviderRegistry, workspace_root: Path) -> Launch:
    conversation = await db.get(Conversation, turn.conversation_id)
    if conversation is None:
        raise LaunchError("conversation_missing", "The conversation no longer exists")
    try:
        spec = registry.get(turn.provider)
    except KeyError as error:
        raise LaunchError("provider_unavailable", str(error)) from error
    message: ConversationMessage | None = None
    if turn.input_message_id is not None:
        message = await db.scalar(
            select(ConversationMessage).where(
                ConversationMessage.conversation_id == conversation.id,
                ConversationMessage.message_id == turn.input_message_id,
            )
        )
    if message is None:
        raise LaunchError("missing_prompt", "The turn has no user message")
    try:
        env = await provider_env(db, conversation.created_by, turn.provider)
    except ProviderEnvError as error:
        raise LaunchError("credential_error", str(error)) from error
    workspace = LocalWorkspace.for_conversation(workspace_root.resolve(), conversation.project_id, conversation.id)
    injection = await load_injection(db, conversation)
    return Launch(conversation, message, injection, env, workspace, spec.command)
