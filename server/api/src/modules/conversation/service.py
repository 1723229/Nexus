from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, func, or_
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.access import authorize, owned_by
from ..project.policy import lock_projects, requiring
from . import cursor
from .exceptions import ConversationNotFoundError, ReadOnlyConversationError
from .models import Conversation
from .schemas import EXECUTION_TAG_KEYS, ConversationPage, ConversationRead, ConversationUpdate
from .status_sync import public_metrics


def _read(row: Conversation) -> ConversationRead:
    return ConversationRead(
        id=row.id,
        title=row.title or row.fallback_title,
        fallback_title=row.fallback_title if not row.title else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
        execution_status=row.execution_status,
        tags={str(key): str(value) for key, value in (row.tags or {}).items() if key not in EXECUTION_TAG_KEYS},
        metrics=public_metrics(row.metrics or {}) or None,
        project_id=row.project_id,
        model=row.model,
        can_write=True,
        can_move=True,
    )


class ConversationService:
    """Everything a caller can read of, or change in, a conversation's index row."""

    async def list_page(
        self, user_id: int, db: AsyncSession, *, limit: int = 20, page_id: str | None = None, project_id: int | None = None
    ) -> ConversationPage:
        """One page of the caller's conversations, newest first, with the id that continues it.

        Raises:
            cursor.InvalidCursorError: The page id is not one this list handed out.
        """
        sort_key = func.coalesce(Conversation.updated_at, Conversation.created_at)
        query = owned_by(user_id)
        if project_id is not None:
            query = query.where(Conversation.project_id == project_id)
        if page_id is not None:
            when, last_id = cursor.decode(page_id)
            query = query.where(or_(sort_key < when, and_(sort_key == when, Conversation.id < last_id)))

        found = await db.execute(query.order_by(sort_key.desc(), Conversation.id.desc()).limit(limit + 1))
        rows = found.scalars().all()
        page = rows[:limit]
        next_page_id = None
        if len(rows) > limit and page:
            last = page[-1]
            next_page_id = cursor.encode(last.updated_at or last.created_at, last.id)

        return ConversationPage(items=[_read(row) for row in page], next_page_id=next_page_id)

    async def batch_get(self, ids: list[UUID], user_id: int, db: AsyncSession) -> list[ConversationRead | None]:
        """The conversations asked for, in the order asked, with null where the caller may not see one."""
        wanted = [str(identifier) for identifier in ids]
        if not wanted:
            return []

        found = await db.scalars(owned_by(user_id).where(Conversation.id.in_(wanted)))
        by_id = {row.id: _read(row) for row in found}

        return [by_id.get(identifier) for identifier in wanted]

    async def update(
        self, conversation_id: str, user_id: int, payload: ConversationUpdate, db: AsyncSession, *, scoped: bool = False
    ) -> ConversationRead:
        """Update this owner’s conversation metadata.

        Raises:
            ConversationNotFoundError: The conversation is gone, or the caller may not see it.
        """
        row = await authorize(db, conversation_id, user_id, scoped=scoped, lock=True)
        if row is None:
            raise ConversationNotFoundError()

        if scoped and "project_id" in payload.model_fields_set:
            raise ReadOnlyConversationError()

        changes = payload.model_dump(exclude_unset=True)
        if row.fallback_title or row.title:
            changes.pop("fallback_title", None)
        if payload.project_id is not None and payload.project_id != row.project_id:
            await lock_projects(db, {payload.project_id})
            await requiring(db, payload.project_id, user_id, "viewer", lock_role=True)
        if not changes:
            return _read(row)
        for field, value in changes.items():
            setattr(row, field, value)
        if changes.keys() != {"fallback_title"}:
            row.updated_at = datetime.now(UTC)
        updated = _read(row)
        await db.commit()
        return updated
