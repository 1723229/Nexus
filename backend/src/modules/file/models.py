from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class FileAsset(Base, TimestampMixin):
    __tablename__ = "file_assets"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("project_definitions.id", ondelete="SET NULL"), nullable=True)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="RESTRICT"), nullable=False)
    object_key: Mapped[str] = mapped_column(String(500), nullable=False, unique=True)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
