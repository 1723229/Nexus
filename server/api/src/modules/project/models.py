"""Project domain: who may see a project, and what each member may do in it.

A project groups conversations, skills and MCP servers. Visibility decides whether it is
reachable at all (``listed``) or only by its members (``private``); the member role
decides what a member may do once they are in.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import SoftDeleteMixin, TimestampMixin
from ...infrastructure.database.session import Base


class ProjectVisibility(StrEnum):
    """Who can see the project exists."""

    PRIVATE = "private"
    LISTED = "listed"


class ProjectMemberRole(StrEnum):
    """What a member may do, strongest first."""

    MAINTAINER = "maintainer"
    MEMBER = "member"
    VIEWER = "viewer"


class JoinRequestStatus(StrEnum):
    """Where a request to join stands."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class Project(Base, TimestampMixin, SoftDeleteMixin):
    """A group of accounts working in the same place."""

    __tablename__ = "project"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    name: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)

    description: Mapped[str | None] = mapped_column(Text, default=None)
    visibility: Mapped[str] = mapped_column(String(20), default=ProjectVisibility.PRIVATE.value)

    __table_args__ = (
        Index("uq_project_name", "name", unique=True, postgresql_where=text("is_deleted = false")),
        CheckConstraint("visibility IN ('private', 'listed')", name="visibility"),
    )

    def __repr__(self) -> str:
        return self.name


class ProjectMember(Base, TimestampMixin):
    """One account's standing in one project."""

    __tablename__ = "project_member"

    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), primary_key=True)

    role: Mapped[str] = mapped_column(String(20), default=ProjectMemberRole.MEMBER.value)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("user_account.id"), default=None)

    __table_args__ = (CheckConstraint("role IN ('maintainer', 'member', 'viewer')", name="role"),)

    def __repr__(self) -> str:
        return f"project={self.project_id} user={self.user_id} role={self.role}"


class ProjectJoinRequest(Base, TimestampMixin):
    """A listed project's request queue; one pending request per account per project."""

    __tablename__ = "project_join_request"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), index=True)

    message: Mapped[str | None] = mapped_column(Text, default=None)
    status: Mapped[str] = mapped_column(String(20), default=JoinRequestStatus.PENDING.value)
    decided_by: Mapped[int | None] = mapped_column(ForeignKey("user_account.id"), default=None)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        Index(
            "uq_project_join_request_pending",
            "project_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        CheckConstraint("status IN ('pending', 'approved', 'rejected', 'cancelled')", name="status"),
    )

    def __repr__(self) -> str:
        return f"project={self.project_id} user={self.user_id} {self.status}"
