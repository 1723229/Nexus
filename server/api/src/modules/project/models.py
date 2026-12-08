"""Projects and the accounts that belong to them."""

from enum import StrEnum

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import SoftDeleteMixin, TimestampMixin
from ...infrastructure.database.session import Base


class ProjectMemberRole(StrEnum):
    """What a member may do, strongest first."""

    MAINTAINER = "maintainer"
    MEMBER = "member"
    VIEWER = "viewer"


class Project(Base, TimestampMixin, SoftDeleteMixin):
    """A group of accounts working in the same place."""

    __tablename__ = "project"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    name: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)

    description: Mapped[str | None] = mapped_column(Text, default=None)
    __table_args__ = (Index("uq_project_name", "name", unique=True, postgresql_where=text("is_deleted = false")),)

    def __repr__(self) -> str:
        return self.name


class ProjectMember(Base, TimestampMixin):
    """One account's standing in one project."""

    __tablename__ = "project_member"

    project_id: Mapped[int] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), primary_key=True)

    role: Mapped[str] = mapped_column(String(20), default=ProjectMemberRole.MEMBER.value)
    added_by: Mapped[int | None] = mapped_column(ForeignKey("user_account.id"), default=None)

    __table_args__ = (
        CheckConstraint("role IN ('maintainer', 'member', 'viewer')", name="role"),
        Index("ix_project_member_user_project", "user_id", "project_id"),
    )

    def __repr__(self) -> str:
        return f"project={self.project_id} user={self.user_id} role={self.role}"
