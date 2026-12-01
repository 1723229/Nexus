from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..common.schemas import EncodableText
from .policy import TeamRole


class TeamCreate(EncodableText):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Annotated[str | None, Field(default=None, max_length=500)]


class TeamRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str | None
    created_by: int
    created_at: datetime
    updated_at: datetime


class TeamMemberCreate(EncodableText):
    user_id: Annotated[int, Field(ge=1)]
    role: TeamRole = TeamRole.MEMBER


class TeamMemberUpdate(EncodableText):
    role: TeamRole


class TeamMemberRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    team_id: int
    user_id: int
    role: TeamRole
    created_at: datetime
