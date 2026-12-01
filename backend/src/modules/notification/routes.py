from fastapi import APIRouter

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import IntIdDep, ItemsPerPageDep, PageDep
from .dependencies import NotificationServiceDep
from .schemas import NotificationRead

router = APIRouter(tags=["Notifications"])


@router.get("/", response_model=list[NotificationRead])
async def list_notifications(
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: NotificationServiceDep,
    page: PageDep = 1,
    items_per_page: ItemsPerPageDep = 100,
) -> list[NotificationRead]:
    notifications = await service.list_for_user(principal.user_id, db)
    return [NotificationRead.model_validate(notification, from_attributes=True) for notification in notifications]


@router.post("/{notification_id}/read", response_model=NotificationRead)
async def mark_notification_read(
    notification_id: IntIdDep,
    principal: CurrentPrincipalDep,
    db: AsyncSessionDep,
    service: NotificationServiceDep,
) -> NotificationRead:
    notification = await service.mark_read(notification_id, principal.user_id, db)
    return NotificationRead.model_validate(notification, from_attributes=True)
