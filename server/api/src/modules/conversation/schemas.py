"""Conversation request and response schemas for the application API."""

import re
from datetime import datetime
from typing import Annotated, Any, ClassVar, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from ..common.resource_selection import ResourcePin
from ..common.schemas import EncodableText, PartialUpdate
from ..model.routing_schemas import EffortValue
from .launch import WORKSPACE

TAG_KEY = re.compile(r"^[a-z0-9]+$")
TAG_VALUE_MAX_LENGTH = 256
TITLE_MAX_LENGTH = 200
FallbackTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=TITLE_MAX_LENGTH)]
IDS_MAX = 99
"""The most conversations one batch read may ask for, the engine's own limit."""

EXECUTION_TAG_KEYS = frozenset({"acpserver", "agentkind", "acpmodel", "executor", "agentprofileid", "agentprofilerevision"})


def check_tags(value: dict[str, str]) -> dict[str, str]:
    """Hold a tag map to the engine's own rules: lowercase alphanumeric keys, values of bounded length."""
    for key, text in value.items():
        if key in EXECUTION_TAG_KEYS:
            raise ValueError("Execution settings are managed by the platform.")
        if not TAG_KEY.fullmatch(key):
            raise ValueError(f"Tag keys are lowercase letters and digits: {key!r}.")

        if len(text) > TAG_VALUE_MAX_LENGTH:
            raise ValueError(f"The value of tag {key!r} is longer than {TAG_VALUE_MAX_LENGTH} characters.")

    return value


class WorkspaceRead(BaseModel):
    working_dir: str = WORKSPACE


class ConversationRead(BaseModel):
    """One conversation as the sidebar and the chat header see it."""

    id: str
    runtime_managed: bool = True
    can_write: bool
    can_move: bool
    workspace: WorkspaceRead = Field(default_factory=WorkspaceRead)
    title: str | None = None
    fallback_title: str | None = None
    created_at: datetime
    updated_at: datetime | None = None
    execution_status: str
    sandbox_status: str | None = None
    project_id: int | None = None
    model: str | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, Any] | None = None


class ConversationDraft(BaseModel):
    id: UUID | None


class ConversationPage(BaseModel):
    """A page of the list, with the page id that continues it, or ``None`` at the end."""

    items: list[ConversationRead]
    next_page_id: str | None = None


class ConversationListQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: Annotated[int, Field(ge=1, le=100)] = 20
    page_id: str | None = None
    project_id: Annotated[int, Field(gt=0)] | Literal["none"] | None = None
    sort_order: Literal["UPDATED_AT_DESC"] = "UPDATED_AT_DESC"


class ConversationBatch(EncodableText):
    ids: Annotated[list[UUID], Field(max_length=IDS_MAX)]


class ConversationUpdate(EncodableText, PartialUpdate):
    """Schema for renaming a conversation or replacing its tags.

    Tags replace the whole map, as the engine's own update does, so a caller adds one by
    sending every tag it wants to keep.
    """

    NOT_NULLABLE: ClassVar[tuple[str, ...]] = ("title", "fallback_title", "tags")

    project_id: Annotated[int | None, Field(gt=0)] = None
    title: Annotated[str | None, Field(description="New title", min_length=1, max_length=TITLE_MAX_LENGTH)] = None
    fallback_title: FallbackTitle | None = None
    tags: Annotated[dict[str, str] | None, Field(description="The complete set of tags")] = None

    @field_validator("title")
    @classmethod
    def _title_is_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None

        stripped = value.strip()
        if not stripped:
            raise ValueError("The title cannot be blank.")

        return stripped

    @field_validator("tags")
    @classmethod
    def _tags_are_well_formed(cls, value: dict[str, str] | None) -> dict[str, str] | None:
        if value is None:
            return None

        return check_tags(value)


class ConversationCreate(EncodableText):
    """Start a conversation using the effective server-side model route."""

    model_config = ConfigDict(extra="forbid")

    skill_selections: list[ResourcePin] = Field(default_factory=list, max_length=100)
    mcp_selections: list[ResourcePin] = Field(default_factory=list, max_length=100)
    conversation_id: UUID | None = None
    project_id: Annotated[int | None, Field(gt=0)] = None
    sandbox_profile_id: Annotated[int | None, Field(gt=0)] = None
    fallback_title: FallbackTitle | None = None
    acp_effort: EffortValue | None = None
    tags: dict[str, str] = Field(default_factory=dict)

    @field_validator("tags")
    @classmethod
    def _public_tags(cls, value: dict[str, str]) -> dict[str, str]:
        return check_tags(value)
