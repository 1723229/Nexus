"""Project request and response schemas."""

from datetime import datetime
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..common.pagination import MAX_INTEGER_ID
from ..common.schemas import EncodableText, PartialUpdate, not_nullable_columns
from .models import Project as ProjectModel
from .models import ProjectMemberRole


class ProjectBase(EncodableText):
    """What every project carries."""

    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, Field(description="Name of the project", min_length=1, max_length=100)]
    description: Annotated[str | None, Field(description="What the project is for", max_length=2000)] = None


class ProjectCreate(ProjectBase):
    """The caller becomes the project owner and its first member."""


class ProjectRead(BaseModel):
    """A project belonging to the caller."""

    id: int
    name: str
    description: str | None = None
    created_by: Annotated[int, Field(description="Current project owner")]
    created_at: datetime
    updated_at: datetime | None = None
    my_role: ProjectMemberRole


class ProjectUpdate(EncodableText, PartialUpdate):
    """Schema for changing a project; only its maintainers may."""

    model_config = ConfigDict(extra="forbid")
    NOT_NULLABLE: ClassVar[tuple[str, ...]] = not_nullable_columns(ProjectModel)

    name: Annotated[str | None, Field(description="Name of the project", min_length=1, max_length=100)] = None
    description: Annotated[str | None, Field(description="What the project is for", max_length=2000)] = None


class ProjectMemberRead(BaseModel):
    """One account's standing in a project."""

    project_id: int
    user_id: int
    role: ProjectMemberRole
    added_by: int | None = None
    created_at: datetime
    username: str | None = None
    name: str | None = None


class ProjectMemberAdd(EncodableText):
    """Schema for putting an account in a project."""

    user_id: Annotated[int | None, Field(ge=1, description="The account's id; or give its username")] = None
    username: Annotated[str | None, Field(min_length=1, max_length=100, description="The account's username")] = None
    role: Annotated[ProjectMemberRole, Field(description="maintainer, member or viewer")] = ProjectMemberRole.MEMBER

    @model_validator(mode="after")
    def _one_way_to_name_the_account(self) -> "ProjectMemberAdd":
        if (self.user_id is None) == (self.username is None):
            raise ValueError("name the account by user_id or by username, not both and not neither")

        return self


class ProjectMemberUpdate(EncodableText):
    """Schema for changing a member's role."""

    role: Annotated[ProjectMemberRole, Field(description="maintainer, member or viewer")]


class ProjectCandidate(BaseModel):
    """The fields needed to pick an account in the membership editor."""

    user_id: int
    username: str
    name: str


MemberId = Annotated[int, Field(strict=True, ge=1, le=MAX_INTEGER_ID)]


class ProjectMembersUpdate(BaseModel):
    """The proposed and last-read sets of project members."""

    model_config = ConfigDict(extra="forbid")

    user_ids: Annotated[set[MemberId], Field(max_length=10_000)]
    expected_user_ids: Annotated[set[MemberId], Field(max_length=10_000)]


class MemoryFileRead(BaseModel):
    """One file of a project's memory, as the memory area lists it."""

    name: str
    size: int
    updated_at: datetime
    revision: str


class MemoryFileContent(MemoryFileRead):
    """A file of a project's memory together with its text."""

    content: str
