"""Changing the sandbox limits, and reading back what happened to the sandboxes. Every change is logged with who made it."""

from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..common.exceptions import ResourceNotFoundError
from ..user.exceptions import UserNotFoundError
from ..user.models import User
from .admin_schemas import EventPage, EventRead, PlatformQuotaWrite, QuotaPage, QuotaRead, UserQuotaWrite
from .events import record
from .models import EventKind, SandboxEvent, SandboxQuota
from .quota import (
    DEFAULT_IDLE_MINUTES,
    DEFAULT_MAX_LIVE,
    DEFAULT_MAX_PER_USER,
    DEFAULT_PLANNING_MEMORY_MIB,
    DEFAULT_RESERVE_PERCENT,
    DEFAULT_RETAIN_DAYS,
)

PLATFORM_COLUMNS = tuple(PlatformQuotaWrite.model_fields)
USER_COLUMNS = ("max_per_user", "memory_mib", "cpu_millicores", "pids_limit")
EVENT_PAGE_SIZE = 50
MAX_EVENT_PAGE_SIZE = 200


class QuotaNotFoundError(ResourceNotFoundError):
    """No such user override."""

    public_detail = "This user has no sandbox limits of their own."


def _values(row: SandboxQuota | None, columns: tuple[str, ...]) -> dict[str, int | None]:
    return {column: getattr(row, column, None) if row is not None else None for column in columns}


class QuotaService:
    async def read(self, db: AsyncSession) -> QuotaPage:
        rows = (await db.scalars(select(SandboxQuota).order_by(SandboxQuota.id))).all()
        platform = next((row for row in rows if row.scope == "platform"), None)
        if platform is None:
            platform = SandboxQuota(
                scope="platform",
                max_live=DEFAULT_MAX_LIVE,
                max_per_user=DEFAULT_MAX_PER_USER,
                idle_minutes=DEFAULT_IDLE_MINUTES,
                retain_days=DEFAULT_RETAIN_DAYS,
                planning_memory_mib=DEFAULT_PLANNING_MEMORY_MIB,
                reserve_percent=DEFAULT_RESERVE_PERCENT,
            )

        return QuotaPage(platform=QuotaRead.of(platform), users=[QuotaRead.of(row) for row in rows if row.scope == "user"])

    async def replace_platform(self, db: AsyncSession, payload: PlatformQuotaWrite, admin_id: int) -> QuotaRead:
        # The row is made if it is not there before it is locked, so two administrators at once take turns on it
        # instead of both trying to make it.
        await db.execute(
            insert(SandboxQuota)
            .values(scope="platform", created_at=text("now()"))
            .on_conflict_do_nothing(index_elements=["scope"], index_where=text("scope = 'platform'"))
        )
        row = await db.scalar(
            select(SandboxQuota)
            .where(SandboxQuota.scope == "platform")
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert row is not None
        before = _values(row, PLATFORM_COLUMNS)
        for column in PLATFORM_COLUMNS:
            setattr(row, column, getattr(payload, column))
        row.updated_by = admin_id
        row.updated_at = datetime.now(UTC)
        record(
            db,
            EventKind.QUOTA_CHANGED,
            actor_type="admin",
            actor_id=admin_id,
            scope="platform",
            before=before,
            after=_values(row, PLATFORM_COLUMNS),
        )
        result = QuotaRead.of(row)
        await db.commit()
        return result

    async def set_user(self, db: AsyncSession, user_id: int, payload: UserQuotaWrite, admin_id: int) -> QuotaRead:
        owner = await db.scalar(
            select(User.id).where(User.id == user_id, User.is_deleted.is_(False)).with_for_update(key_share=True)
        )
        if owner is None:
            raise UserNotFoundError()
        row = await db.scalar(
            select(SandboxQuota)
            .where(SandboxQuota.scope == "user", SandboxQuota.user_id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        before = _values(row, USER_COLUMNS)
        if row is None:
            row = SandboxQuota(scope="user", user_id=user_id)
            db.add(row)
        for column in USER_COLUMNS:
            setattr(row, column, getattr(payload, column))
        row.updated_by = admin_id
        row.updated_at = datetime.now(UTC)
        record(
            db,
            EventKind.QUOTA_CHANGED,
            actor_type="admin",
            actor_id=admin_id,
            scope="user",
            user_id=user_id,
            before=before,
            after=_values(row, USER_COLUMNS),
        )
        result = QuotaRead.of(row)
        await db.commit()
        return result

    async def remove_user(self, db: AsyncSession, user_id: int, admin_id: int) -> None:
        await db.scalar(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
        row = await db.scalar(
            select(SandboxQuota).where(SandboxQuota.scope == "user", SandboxQuota.user_id == user_id).with_for_update()
        )
        if row is None:
            raise QuotaNotFoundError()
        record(
            db,
            EventKind.QUOTA_CHANGED,
            actor_type="admin",
            actor_id=admin_id,
            scope="user",
            user_id=user_id,
            before=_values(row, USER_COLUMNS),
            after=None,
        )
        await db.delete(row)
        await db.commit()


class EventService:
    async def page(
        self, db: AsyncSession, *, limit: int = EVENT_PAGE_SIZE, before: int | None = None, kind: str | None = None
    ) -> EventPage:
        """The newest events first; ``before`` is the id the previous page ended on."""
        query = select(SandboxEvent).order_by(SandboxEvent.id.desc()).limit(min(limit, MAX_EVENT_PAGE_SIZE) + 1)
        if before is not None:
            query = query.where(SandboxEvent.id < before)
        if kind is not None:
            query = query.where(SandboxEvent.kind == kind)
        rows = list((await db.scalars(query)).all())
        size = min(limit, MAX_EVENT_PAGE_SIZE)
        page = rows[:size]

        return EventPage(items=[EventRead.of(row) for row in page], next_page_id=page[-1].id if len(rows) > size else None)
