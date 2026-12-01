from datetime import datetime
from typing import Annotated

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from ..common.schemas import EncodableText
from .lifecycle import SkillState


class SkillCreate(EncodableText):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    description: Annotated[str | None, Field(default=None, max_length=5000)]
    content: Annotated[
        str,
        Field(
            min_length=1,
            max_length=100_000,
            validation_alias=AliasChoices("content", "body"),
        ),
    ]


class NativeSkillUpdate(EncodableText):
    expectedVersion: Annotated[int | None, Field(default=None, ge=1)] = None
    name: Annotated[str | None, Field(default=None, min_length=1, max_length=120)] = None
    displayTitle: Annotated[str | None, Field(default=None, max_length=120)] = None
    description: Annotated[str | None, Field(default=None, max_length=5000)] = None
    body: Annotated[str | None, Field(default=None, min_length=1, max_length=100_000)] = None
    frontmatter: dict[str, object] | None = None
    category: Annotated[str | None, Field(default=None, max_length=120)] = None
    alwaysApply: bool | None = None


class SkillRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    created_by: int
    name: str
    description: str | None
    created_at: datetime


class SkillVersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    skill_id: int
    parent_version_id: int | None
    version: int
    content: str
    state: SkillState
    created_at: datetime


class SkillEvaluationCreate(EncodableText):
    score: Annotated[int, Field(ge=0, le=100)]
    feedback: Annotated[str | None, Field(default=None, max_length=5000)]


class SkillEvaluationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    skill_version_id: int
    evaluator_id: int
    score: int
    feedback: str | None
    created_at: datetime


class SkillEvolutionCreate(EncodableText):
    content: Annotated[str, Field(min_length=1, max_length=100_000)]
    reason: Annotated[str | None, Field(default=None, max_length=5000)]
