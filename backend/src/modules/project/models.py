from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base
from .policy import ProjectRole


class Project(Base, TimestampMixin):
    __tablename__ = "project_definitions"
    __table_args__ = (
        Index("ix_projects_team_id", "team_id"),
        UniqueConstraint("team_id", "name", name="uq_projects_team_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    team_id: Mapped[int] = mapped_column(ForeignKey("team_definitions.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    instructions: Mapped[str | None] = mapped_column(Text, default=None)
    context_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class ProjectMember(Base, TimestampMixin):
    __tablename__ = "project_members"
    __table_args__ = (UniqueConstraint("project_id", "user_id", name="uq_project_members_project_user"),)

    project_id: Mapped[int] = mapped_column(ForeignKey("project_definitions.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="CASCADE"), primary_key=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default=ProjectRole.VIEWER.value)
