from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..common.schemas import EncodableText
from .policy import ProjectRole


class ProjectCreate(EncodableText):
    team_id: Annotated[int, Field(ge=1)]
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Annotated[str | None, Field(default=None, max_length=5000)]


class ProjectUpdate(EncodableText):
    name: Annotated[str | None, Field(default=None, min_length=1, max_length=120)] = None
    description: Annotated[str | None, Field(default=None, max_length=5000)] = None
    instructions: Annotated[str | None, Field(default=None, max_length=50_000)] = None
    context_revision: Annotated[int | None, Field(default=None, ge=0)] = None


class ProjectRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    team_id: int
    name: str
    description: str | None
    instructions: str | None
    context_revision: int
    created_by: int
    created_at: datetime
    updated_at: datetime


class ProjectMemberCreate(EncodableText):
    user_id: Annotated[int, Field(ge=1)]
    role: ProjectRole = ProjectRole.VIEWER


class ProjectMemberUpdate(EncodableText):
    role: ProjectRole


class ProjectMemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    project_id: int
    user_id: int
    role: ProjectRole
    created_at: datetime
