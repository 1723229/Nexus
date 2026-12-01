from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import ResourceNotFoundError
from .models import Notification


class NotificationService:
    async def list_for_user(self, user_id: int, db: AsyncSession) -> list[Notification]:
        result = await db.execute(select(Notification).where(Notification.user_id == user_id).order_by(Notification.id.desc()))
        return list(result.scalars().all())

    async def mark_read(self, notification_id: int, user_id: int, db: AsyncSession) -> Notification:
        notification = await db.scalar(
            select(Notification).where(Notification.id == notification_id, Notification.user_id == user_id)
        )
        if notification is None:
            raise ResourceNotFoundError("Notification not found")
        notification.read_at = datetime.now(UTC)
        await db.commit()
        await db.refresh(notification)
        return notification
