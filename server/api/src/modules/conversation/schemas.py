"""Conversation request and response schemas, shaped like what the frontend already parses.

The engine's own conversation objects carry an agent, a workspace and a policy that this
database does not hold. The frontend reads a handful of them, and tolerates the rest being
absent, so a list item carries only those: the id, title and timestamps, the status, the tags,
the metrics, and a small agent that names the adapter and the model.
"""

import re
from datetime import datetime
from typing import Annotated, Any, ClassVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..common.schemas import EncodableText, PartialUpdate
from .launch import WORKSPACE
from .models import AgentKind

TAG_KEY = re.compile(r"^[a-z0-9]+$")
TAG_VALUE_MAX_LENGTH = 256
TITLE_MAX_LENGTH = 200
IDS_MAX = 99
"""The most conversations one batch read may ask for, the engine's own limit."""

ACP_AGENT_KIND = "ACPAgent"
"""What the frontend reads as an ACP conversation; anything else shows as a native agent."""

ACP_SERVER_TAG = "acpserver"
"""The tag the frontend reads the adapter from, and the one it names it in when it starts a conversation."""


def check_tags(value: dict[str, str]) -> dict[str, str]:
    """Hold a tag map to the engine's own rules: lowercase alphanumeric keys, values of bounded length."""
    for key, text in value.items():
        if not TAG_KEY.fullmatch(key):
            raise ValueError(f"Tag keys are lowercase letters and digits: {key!r}.")

        if len(text) > TAG_VALUE_MAX_LENGTH:
            raise ValueError(f"The value of tag {key!r} is longer than {TAG_VALUE_MAX_LENGTH} characters.")

    return value


class AgentRead(BaseModel):
    """The adapter a conversation runs and the model it was given, as the frontend reads them."""

    kind: str = ACP_AGENT_KIND
    acp_server: str
    acp_model: str | None = None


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
    created_at: datetime
    updated_at: datetime | None = None
    execution_status: str
    project_id: int | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    metrics: dict[str, Any] | None = None
    agent: AgentRead


class ConversationPage(BaseModel):
    """A page of the list, with the page id that continues it, or ``None`` at the end."""

    items: list[ConversationRead]
    next_page_id: str | None = None


class ConversationMove(EncodableText):
    from_project_id: Annotated[int | None, Field(gt=0)]
    project_id: Annotated[int | None, Field(gt=0)]


class ConversationUpdate(EncodableText, PartialUpdate):
    """Schema for renaming a conversation or replacing its tags.

    Tags replace the whole map, as the engine's own update does, so a caller adds one by
    sending every tag it wants to keep.
    """

    NOT_NULLABLE: ClassVar[tuple[str, ...]] = ("title", "tags")

    title: Annotated[str | None, Field(description="New title", min_length=1, max_length=TITLE_MAX_LENGTH)] = None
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
    """What the API reads from a request to start a conversation; everything else in it is dropped.

    The frontend sends an engine start request: client tools, hooks, plugins, a worktree, an agent
    profile, its own user id. None of that reaches the engine, because the API writes the engine's
    request itself. Unknown fields are therefore ignored rather than refused, which keeps the
    frontend's request working while the dangerous ones go nowhere.
    """

    model_config = ConfigDict(extra="ignore")

    conversation_id: UUID | None = None
    project_id: Annotated[int | None, Field(gt=0)] = None
    sandbox_profile_id: Annotated[int | None, Field(gt=0)] = None
    tags: dict[str, str]

    @field_validator("tags")
    @classmethod
    def _tags_name_an_adapter(cls, value: dict[str, str]) -> dict[str, str]:
        check_tags(value)
        if value.get(ACP_SERVER_TAG) not in {kind.value for kind in AgentKind}:
            raise ValueError(f"The {ACP_SERVER_TAG} tag must name one of: {', '.join(kind.value for kind in AgentKind)}.")

        return value

    @property
    def agent_kind(self) -> str:
        """The adapter the conversation runs, as the tag names it."""
        return self.tags[ACP_SERVER_TAG]
