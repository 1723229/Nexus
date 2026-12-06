"""Request and response schemas of the skill registry.

Bindings are global or personal.
A file's bytes travel base64 encoded; list and read answers carry metadata only.
"""

import base64
import binascii
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..common.schemas import EncodableText
from .models import MAX_FILE_BYTES

NAME_PATTERN = r"^[a-zA-Z0-9_-]+$"
Name = Annotated[str, Field(min_length=1, max_length=100, pattern=NAME_PATTERN)]
Scope = Literal["global", "user"]
Description = Annotated[str | None, Field(max_length=2000)]
Content = Annotated[str, Field(max_length=MAX_FILE_BYTES)]
Mode = Annotated[int, Field(ge=0, le=0o7777, description="Unix permission bits")]
Category = Annotated[str | None, Field(max_length=80)]
Triggers = Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(max_length=32)]
FILES_MAX = 200
Note = Annotated[str | None, Field(max_length=2000)]


class SkillFileIn(EncodableText):
    path: Annotated[str, Field(min_length=1, max_length=500)]
    mode: Mode = 0o644
    content_base64: str = Field(repr=False)

    @field_validator("content_base64")
    @classmethod
    def _base64(cls, value: str) -> str:
        try:
            base64.b64decode(value, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("is not valid base64") from error

        return value

    def data(self) -> bytes:
        return base64.b64decode(self.content_base64)


class SkillCreate(EncodableText):
    """Define a skill: its first draft and where it is in force."""

    model_config = ConfigDict(extra="forbid")
    name: Name
    scope: Scope = "user"
    description: Description = None
    category: Category = None
    triggers: Triggers = Field(default_factory=list)
    content: Content
    files: Annotated[list[SkillFileIn], Field(max_length=FILES_MAX)] = Field(default_factory=list)
    enabled: bool = True


class ForkSkill(EncodableText):
    name: Name
    version: Annotated[int, Field(ge=1)]


class SkillUpdate(EncodableText):
    """Rename a skill. Omit a field to keep it."""

    name: Name | None = None


class DraftUpdate(EncodableText):
    """Edit the draft: omit a field to keep it; files replace the whole file set when sent."""

    description: Description = None
    category: Category = None
    triggers: Triggers | None = None
    content: Content | None = None
    note: Note = None
    files: Annotated[list[SkillFileIn], Field(max_length=FILES_MAX)] | None = None


class SkillBindingRead(BaseModel):
    id: int
    skill_id: int
    scope: Scope
    name: str
    user_id: int | None = None
    enabled: bool


class SkillBindingCreate(EncodableText):
    model_config = ConfigDict(extra="forbid")
    scope: Scope = "user"
    enabled: bool = True


class SkillBindingUpdate(EncodableText):
    enabled: bool


class SkillFileRead(BaseModel):
    path: str
    mode: int
    size: int
    sha256: str


class SkillVersionRead(BaseModel):
    id: int
    skill_id: int
    version: int
    status: Literal["draft", "published", "archived"]
    description: str | None = None
    content_hash: str
    category: Category = None
    triggers: Triggers = Field(default_factory=list)
    source_ref: str | None = None
    source: str
    note: str | None = None
    parent_version_id: int | None = None
    created_by: int
    created_at: datetime
    published_at: datetime | None = None
    files: list[SkillFileRead] = Field(default_factory=list)


class SkillVersionContent(SkillVersionRead):
    content: str


class ResolvedSkill(BaseModel):
    """One skill as a session would carry it: the published version, with file metadata."""

    skill_id: int
    version_id: int
    version: int
    scope: Scope
    name: str
    description: str | None = None
    content: str
    content_hash: str
    files: list[SkillFileRead] = Field(default_factory=list)


class SkillRead(BaseModel):
    id: int
    name: str
    created_by: int
    created_at: datetime
    updated_at: datetime | None = None
    published: SkillVersionRead | None = None
    has_draft: bool = False
    bindings: list[SkillBindingRead] = Field(default_factory=list)
