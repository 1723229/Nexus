"""Request and response schemas of scheduled tasks."""

from datetime import datetime
from typing import Annotated, ClassVar, Literal

from pydantic import BaseModel, Field

from ..common.schemas import EncodableText, PartialUpdate

AgentKind = Literal["claude-code", "codex"]
Overlap = Literal["skip", "allow"]

Name = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^\S(.*\S)?$")]
Cron = Annotated[str, Field(min_length=1, max_length=100)]
Zone = Annotated[str, Field(min_length=1, max_length=64)]
Prompt = Annotated[str, Field(min_length=1, max_length=20000)]


class ScheduleCreate(EncodableText):
    """Define a task: what to send, to which adapter, and when."""

    name: Name
    cron: Cron
    prompt: Prompt
    timezone: Zone = "UTC"
    agent_kind: AgentKind = "claude-code"
    project_id: Annotated[int | None, Field(ge=1)] = None
    overlap_policy: Overlap = "skip"
    enabled: bool = True


class ScheduleUpdate(EncodableText, PartialUpdate):
    """Change a task: omit a field to keep it. Switching a task on again starts counting from now."""

    NOT_NULLABLE: ClassVar[tuple[str, ...]] = (
        "name",
        "cron",
        "prompt",
        "timezone",
        "agent_kind",
        "overlap_policy",
        "enabled",
    )

    name: Name | None = None
    cron: Cron | None = None
    prompt: Prompt | None = None
    timezone: Zone | None = None
    agent_kind: AgentKind | None = None
    overlap_policy: Overlap | None = None
    enabled: bool | None = None


class ScheduleExecutionRead(BaseModel):
    id: int
    job_id: int
    tick: str
    status: str
    conversation_id: str | None = None
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None


class ScheduleRead(BaseModel):
    id: int
    name: str
    cron: str
    timezone: str
    prompt: str
    agent_kind: str
    project_id: int | None = None
    overlap_policy: str
    enabled: bool
    next_run_at: datetime | None = None
    last_triggered_at: datetime | None = None
    disabled_reason: str | None = None
    disabled_detail: str | None = None
    disabled_at: datetime | None = None
    created_at: datetime
    last_run: ScheduleExecutionRead | None = None
