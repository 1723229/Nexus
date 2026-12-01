from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base
from .lifecycle import SkillState


class Skill(Base, TimestampMixin):
    __tablename__ = "skill_definitions"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, default=None)


class SkillVersion(Base, TimestampMixin):
    __tablename__ = "skill_versions"
    __table_args__ = (UniqueConstraint("skill_id", "version", name="uq_skill_versions_skill_version"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skill_definitions.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(20), nullable=False, default=SkillState.DRAFT.value)
    parent_version_id: Mapped[int | None] = mapped_column(ForeignKey("skill_versions.id", ondelete="SET NULL"), default=None)


class SkillEvaluation(Base, TimestampMixin):
    __tablename__ = "skill_evaluations"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    skill_version_id: Mapped[int] = mapped_column(ForeignKey("skill_versions.id", ondelete="CASCADE"), nullable=False)
    evaluator_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    score: Mapped[int] = mapped_column(Integer, nullable=False)
    feedback: Mapped[str | None] = mapped_column(Text, default=None)


class SkillFile(Base, TimestampMixin):
    """A file stored alongside a skill definition."""

    __tablename__ = "skill_files"
    __table_args__ = (UniqueConstraint("skill_id", "relative_path", name="uq_skill_files_skill_path"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    skill_id: Mapped[int] = mapped_column(ForeignKey("skill_definitions.id", ondelete="CASCADE"), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(500), nullable=False)
    object_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    author: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, default="file")
    is_executable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_binary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
