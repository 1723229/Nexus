"""Project request and response schemas."""

from datetime import datetime
from typing import Annotated, ClassVar

from pydantic import BaseModel, Field, model_validator

from ..common.schemas import EncodableText, PartialUpdate, not_nullable_columns
from .models import JoinRequestStatus, ProjectMemberRole, ProjectVisibility
from .models import Project as ProjectModel


class ProjectBase(EncodableText):
    """What every project carries."""

    name: Annotated[str, Field(description="Name of the project", min_length=1, max_length=100)]
    description: Annotated[str | None, Field(description="What the project is for", max_length=2000)] = None


class ProjectCreate(ProjectBase):
    """Schema for creating a project; the caller becomes its maintainer."""

    visibility: Annotated[ProjectVisibility, Field(description="private, or listed for anyone to ask to join")] = (
        ProjectVisibility.PRIVATE
    )


class ProjectRead(BaseModel):
    """A project as its members, and anyone looking at a listed one, see it."""

    id: int
    name: str
    description: str | None = None
    visibility: ProjectVisibility
    created_by: int
    created_at: datetime
    updated_at: datetime | None = None
    my_role: ProjectMemberRole | None = None


class ProjectUpdate(EncodableText, PartialUpdate):
    """Schema for changing a project; only its maintainers may."""

    NOT_NULLABLE: ClassVar[tuple[str, ...]] = not_nullable_columns(ProjectModel)

    name: Annotated[str | None, Field(description="Name of the project", min_length=1, max_length=100)] = None
    description: Annotated[str | None, Field(description="What the project is for", max_length=2000)] = None
    visibility: Annotated[ProjectVisibility | None, Field(description="private, or listed")] = None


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


class JoinRequestCreate(EncodableText):
    """Schema for asking to join a listed project."""

    message: Annotated[str | None, Field(description="Why you want in", max_length=2000)] = None


class JoinRequestRead(BaseModel):
    """A request waiting for, or given, an answer."""

    id: int
    project_id: int
    user_id: int
    message: str | None = None
    status: JoinRequestStatus
    decided_by: int | None = None
    decided_at: datetime | None = None
    created_at: datetime
    username: str | None = None
    name: str | None = None


class JoinRequestDecision(EncodableText):
    """Schema for a maintainer answering a request."""

    status: Annotated[JoinRequestStatus, Field(description="approved or rejected")]


class MemoryFileRead(BaseModel):
    """One file of a project's memory, as the memory area lists it."""

    name: str
    size: int
    updated_at: datetime
    revision: str


class MemoryFileContent(MemoryFileRead):
    """A file of a project's memory together with its text."""

    content: str
