from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from ...infrastructure.config.settings import get_settings
from ..common.schemas import EncodableText


class ConversationCreate(EncodableText):
    project_id: Annotated[int, Field(ge=1)]
    title: Annotated[str, Field(min_length=1, max_length=200)]
    agent_id: Annotated[int | str | None, Field(default=None)]
    provider: Annotated[str, Field(min_length=1, max_length=80)] = Field(
        default_factory=lambda: get_settings().ACP_DEFAULT_PROVIDER
    )


class ConversationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    project_id: int
    created_by: int
    title: str
    agent_id: int | None
    provider: str
    provider_session_id: str | None
    created_at: datetime
    updated_at: datetime


class MessageCreate(EncodableText):
    content: Annotated[str, Field(min_length=1, max_length=100_000)]
    # The client may name its message, so what it showed before the answer arrived and what is stored are one message.
    message_id: Annotated[str | None, Field(default=None, pattern=r"^[A-Za-z0-9_-]{8,64}$")] = None
    idempotency_key: Annotated[str | None, Field(default=None, max_length=255)] = None
    parent_message_id: Annotated[str | None, Field(default=None, max_length=64)] = None
    endpoint: Annotated[str | None, Field(default=None, max_length=120)] = None
    model: Annotated[str | None, Field(default=None, max_length=160)] = None
    reasoning_override: dict[str, Any] | None = None
    artifacts_mode: Annotated[str | None, Field(default=None, max_length=32)] = None
    attachments: list[dict[str, Any]] = Field(default_factory=list)
    files: list[dict[str, Any]] = Field(default_factory=list)


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    conversation_id: int
    sequence: int
    role: str
    content: str
    created_by: int
    message_id: str
    parent_message_id: str | None
    sender: str
    is_created_by_user: bool
    endpoint: str | None
    model: str | None
    content_json: str | None
    reasoning_override_json: str | None
    artifacts_mode: str | None
    attachments_json: str | None
    files_json: str | None
    feedback_json: str | None
    is_final: bool
    error: str | None
    created_at: datetime

    @property
    def conversationId(self) -> str:  # noqa: N802 - public client contract
        return str(self.conversation_id)

    @property
    def messageId(self) -> str:  # noqa: N802 - public client contract
        return self.message_id
