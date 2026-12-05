"""Skill domain: a skill's identity, its versions, their files, and where it applies.

A skill row only names the skill. Its content lives in versions: editing changes the one
draft, publishing freezes it, and a published version is never written again. A binding
puts a skill in force for everybody (global), for one account (user) or for one project.
"""

from datetime import datetime
from enum import StrEnum

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, LargeBinary, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import SoftDeleteMixin, TimestampMixin
from ...infrastructure.database.session import Base

MAX_FILE_BYTES = 1024 * 1024
MAX_VERSION_BYTES = 10 * 1024 * 1024


class VersionStatus(StrEnum):
    """Where a version stands."""

    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class VersionSource(StrEnum):
    """Where a version's content came from."""

    MANUAL = "manual"
    UPLOAD = "upload"
    MARKET = "market"
    AGENT = "agent"
    EVOLUTION = "evolution"


class BindingScope(StrEnum):
    """Who a binding puts the skill in front of."""

    GLOBAL = "global"
    USER = "user"
    PROJECT = "project"


class Skill(Base, TimestampMixin, SoftDeleteMixin):
    """A skill's identity; what it says is in its versions."""

    __tablename__ = "skill"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    name: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"), index=True)

    def __repr__(self) -> str:
        return self.name


class SkillVersion(Base, TimestampMixin):
    """One state of a skill's content; a published one is read-only."""

    __tablename__ = "skill_version"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    skill_id: Mapped[int] = mapped_column(ForeignKey("skill.id", ondelete="CASCADE"), index=True)
    version: Mapped[int]
    created_by: Mapped[int] = mapped_column(ForeignKey("user_account.id"))
    content: Mapped[str] = mapped_column(Text)
    content_hash: Mapped[str] = mapped_column(String(64))

    status: Mapped[str] = mapped_column(String(20), default=VersionStatus.DRAFT.value)
    description: Mapped[str | None] = mapped_column(Text, default=None)
    source: Mapped[str] = mapped_column(String(20), default=VersionSource.MANUAL.value)
    source_ref: Mapped[str | None] = mapped_column(String(200), default=None)
    parent_version_id: Mapped[int | None] = mapped_column(ForeignKey("skill_version.id"), default=None)
    note: Mapped[str | None] = mapped_column(Text, default=None)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)

    __table_args__ = (
        UniqueConstraint("skill_id", "version"),
        Index("uq_skill_version_published", "skill_id", unique=True, postgresql_where=text("status = 'published'")),
        Index("uq_skill_version_draft", "skill_id", unique=True, postgresql_where=text("status = 'draft'")),
        CheckConstraint("status IN ('draft', 'published', 'archived')", name="status"),
        CheckConstraint("source IN ('manual', 'upload', 'market', 'agent', 'evolution')", name="source"),
        CheckConstraint("version >= 1", name="version"),
    )

    def __repr__(self) -> str:
        return f"skill={self.skill_id} v{self.version} {self.status}"


class SkillFile(Base, TimestampMixin):
    """One file of a version, with the permission bits a script needs to run."""

    __tablename__ = "skill_file"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    version_id: Mapped[int] = mapped_column(ForeignKey("skill_version.id", ondelete="CASCADE"), index=True)
    path: Mapped[str] = mapped_column(String(500))
    mode: Mapped[int]
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary)

    __table_args__ = (
        UniqueConstraint("version_id", "path"),
        CheckConstraint("mode >= 0 AND mode <= 4095", name="mode"),
        CheckConstraint(f"size >= 0 AND size <= {MAX_FILE_BYTES}", name="size"),
    )

    def __repr__(self) -> str:
        return f"version={self.version_id} {self.path}"


class SkillBinding(Base, TimestampMixin):
    """Puts a skill in force for everybody, one account or one project; the name is the skill's, copied."""

    __tablename__ = "skill_binding"

    id: Mapped[int] = mapped_column("id", autoincrement=True, nullable=False, primary_key=True, init=False)

    skill_id: Mapped[int] = mapped_column(ForeignKey("skill.id", ondelete="CASCADE"), index=True)
    scope: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(100))

    user_id: Mapped[int | None] = mapped_column(ForeignKey("user_account.id", ondelete="CASCADE"), default=None, index=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project.id", ondelete="CASCADE"), default=None, index=True)
    enabled: Mapped[bool] = mapped_column(default=True)

    __table_args__ = (
        CheckConstraint("scope IN ('global', 'user', 'project')", name="scope"),
        CheckConstraint(
            "(scope = 'global' AND user_id IS NULL AND project_id IS NULL)"
            " OR (scope = 'user' AND user_id IS NOT NULL AND project_id IS NULL)"
            " OR (scope = 'project' AND project_id IS NOT NULL AND user_id IS NULL)",
            name="scope_owner",
        ),
        Index("uq_skill_binding_global", "name", unique=True, postgresql_where=text("scope = 'global'")),
        Index("uq_skill_binding_user", "user_id", "name", unique=True, postgresql_where=text("scope = 'user'")),
        Index("uq_skill_binding_project", "project_id", "name", unique=True, postgresql_where=text("scope = 'project'")),
    )

    def __repr__(self) -> str:
        return f"{self.scope}:{self.name}"
