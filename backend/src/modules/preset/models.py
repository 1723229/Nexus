from uuid import uuid4

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ...infrastructure.database.models import TimestampMixin
from ...infrastructure.database.session import Base


class Preset(Base, TimestampMixin):
    __tablename__ = "user_presets"
    __table_args__ = (UniqueConstraint("user_id", "preset_id", name="uq_user_presets_user_preset"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="CASCADE"), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    preset_id: Mapped[str] = mapped_column(String(64), nullable=False, default_factory=lambda: uuid4().hex)
    is_default: Mapped[bool] = mapped_column(default=False)
