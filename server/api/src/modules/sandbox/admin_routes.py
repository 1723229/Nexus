"""The administrator's sandbox routes: the limits, the running sandboxes, and the log of what happened to them."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response
from pydantic import BaseModel
from sqlalchemy import select

from ...infrastructure.auth.dependencies import get_current_superuser
from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.auth.scope import carries_a_scope
from ...infrastructure.dependencies import AsyncSessionDep
from ..common.pagination import MAX_INTEGER_ID
from ..conversation.models import Conversation
from ..conversation.reservation import count_active
from ..conversation.runtime import get_driver, stop_instance
from ..user.models import User
from .admin_schemas import EventPage, PlatformQuotaWrite, QuotaPage, QuotaRead, UserQuotaWrite
from .capacity import capacity
from .driver import RunnerInfo
from .events import record
from .exceptions import ScopedCredentialCannotWriteSandboxProfileError
from .models import ACTIVE_STATES, EventKind, SandboxInstance
from .quota import limits
from .quota_service import MAX_EVENT_PAGE_SIZE, EventService, QuotaService

UserIdDep = Annotated[int, Path(ge=1, le=MAX_INTEGER_ID, description="User ID")]

router = APIRouter(prefix="/api/admin/sandbox", tags=["Sandbox administration"], dependencies=[Depends(get_current_superuser)])
quota = QuotaService()
events = EventService()


async def _writer(principal: CurrentPrincipalDep) -> CurrentPrincipalDep:
    """The caller of a change: refused when the credential carries a scope."""
    if carries_a_scope(principal):
        raise ScopedCredentialCannotWriteSandboxProfileError()

    return principal


WriterDep = Annotated[CurrentPrincipalDep, Depends(_writer)]


class InstanceRead(BaseModel):
    conversation_id: str
    owner_id: int
    owner: str
    title: str | None
    state: str
    execution_status: str
    container_id: str | None
    memory_mib: int | None
    cpu_millicores: int | None
    pids_limit: int | None
    started_at: datetime | None
    last_active_at: datetime | None


@router.get("/quota", response_model=QuotaPage, summary="The platform's sandbox limits and every user's own")
async def read_quota(db: AsyncSessionDep) -> QuotaPage:
    return await quota.read(db)


@router.put("/quota", response_model=QuotaRead, summary="Set the platform's sandbox limits")
async def replace_platform_quota(payload: PlatformQuotaWrite, db: AsyncSessionDep, principal: WriterDep) -> QuotaRead:
    return await quota.replace_platform(db, payload, principal.user_id)


@router.put("/quota/users/{user_id}", response_model=QuotaRead, summary="Set one user's own sandbox limits")
async def set_user_quota(user_id: UserIdDep, payload: UserQuotaWrite, db: AsyncSessionDep, principal: WriterDep) -> QuotaRead:
    return await quota.set_user(db, user_id, payload, principal.user_id)


@router.delete("/quota/users/{user_id}", status_code=204, summary="Remove one user's own limits, so the platform's apply")
async def remove_user_quota(user_id: UserIdDep, db: AsyncSessionDep, principal: WriterDep) -> Response:
    await quota.remove_user(db, user_id, principal.user_id)

    return Response(status_code=204)


class CapacityRead(BaseModel):
    used: int
    total: int
    available: int
    memory_slots: int
    cpu_slots: int
    admin_limit: int
    host: RunnerInfo


@router.get("/capacity", summary="Current sandbox capacity and host resources")
async def read_capacity(db: AsyncSessionDep) -> CapacityRead:
    host = await get_driver().info()
    computed = capacity(host, await limits(db))
    used = await count_active(db)
    return CapacityRead(
        used=used,
        total=computed.total,
        available=max(0, computed.total - used),
        memory_slots=computed.memory_slots,
        cpu_slots=computed.cpu_slots,
        admin_limit=computed.admin_limit,
        host=host,
    )


@router.get("/instances", response_model=list[InstanceRead], summary="The sandboxes that exist now, and whose they are")
async def list_instances(db: AsyncSessionDep) -> list[InstanceRead]:
    found = await db.execute(
        select(SandboxInstance, Conversation, User)
        .join(Conversation, Conversation.id == SandboxInstance.conversation_id)
        .join(User, User.id == Conversation.owner_id)
        .where(SandboxInstance.state.in_(ACTIVE_STATES))
        .order_by(SandboxInstance.created_at.desc())
    )

    return [
        InstanceRead(
            conversation_id=conversation.id,
            owner_id=user.id,
            owner=user.username,
            title=conversation.title or conversation.fallback_title,
            state=instance.state,
            execution_status=conversation.execution_status,
            container_id=instance.container_id,
            memory_mib=instance.memory_mib,
            cpu_millicores=instance.cpu_millicores,
            pids_limit=instance.pids_limit,
            started_at=instance.started_at,
            last_active_at=instance.last_active_at,
        )
        for instance, conversation, user in found.all()
    ]


@router.post("/instances/{conversation_id}/stop", status_code=204, summary="Stop a conversation's sandbox, whoever owns it")
async def stop_instance_of(
    conversation_id: Annotated[str, Path(min_length=1, max_length=64)], db: AsyncSessionDep, principal: WriterDep
) -> Response:
    stopped = await stop_instance(db, conversation_id, get_driver(), actor_type="admin", actor_id=principal.user_id)
    if not stopped:
        record(
            db,
            EventKind.STOPPED_BY_ADMIN,
            actor_type="admin",
            actor_id=principal.user_id,
            conversation_id=conversation_id,
            had_container=False,
        )
        await db.commit()

    return Response(status_code=204)


@router.get("/events", response_model=EventPage, summary="What happened to the sandboxes and to their limits, newest first")
async def list_events(
    db: AsyncSessionDep,
    limit: Annotated[int, Query(ge=1, le=MAX_EVENT_PAGE_SIZE)] = 50,
    before: Annotated[int | None, Query(ge=1, le=MAX_INTEGER_ID, description="The next_page_id of the previous page")] = None,
    kind: Annotated[str | None, Query(max_length=40)] = None,
) -> EventPage:
    return await events.page(db, limit=limit, before=before, kind=kind)
