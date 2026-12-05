"""Reading and renaming the conversations a caller may see.

Active project conversations follow current membership. Personal and archived history belongs
to its creator. The list orders by updated_at, so every write here sets it. The batch read
answers null for anything the caller may not see.
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import Nullable, Select, and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..gateway.access import authorize
from ..project.models import Project, ProjectMember, ProjectMemberRole
from . import cursor
from .exceptions import ConversationNotFoundError, ReadOnlyConversationError
from .models import Conversation
from .schemas import AgentRead, ConversationPage, ConversationRead, ConversationUpdate


def _read(row: Conversation, user_id: int, project_role: str | None, project_deleted: bool | None) -> ConversationRead:
    owner = row.owner_id == user_id
    project_writer = project_role in (ProjectMemberRole.MEMBER, ProjectMemberRole.MAINTAINER)
    return ConversationRead(
        id=row.id,
        title=row.title,
        created_at=row.created_at,
        updated_at=row.updated_at,
        execution_status=row.execution_status,
        tags={str(key): str(value) for key, value in (row.tags or {}).items()},
        metrics=row.metrics or None,
        project_id=row.project_id,
        can_write=project_writer or (owner and (row.project_id is None or project_deleted is True)),
        can_move=owner and (row.project_id is None or project_deleted is True or project_writer),
        agent=AgentRead(acp_server=row.agent_kind, acp_model=row.model),
    )


def _visible(user_id: int) -> Select[Conversation, str | None, bool | None]:
    return (
        select(Conversation, Nullable(ProjectMember.role), Nullable(Project.is_deleted))
        .outerjoin(Project, Project.id == Conversation.project_id)
        .outerjoin(
            ProjectMember,
            and_(ProjectMember.project_id == Project.id, ProjectMember.user_id == user_id, Project.is_deleted.is_(False)),
        )
        .where(
            Conversation.is_deleted.is_(False),
            or_(
                ProjectMember.role.is_not(None),
                and_(Conversation.owner_id == user_id, or_(Conversation.project_id.is_(None), Project.is_deleted.is_(True))),
            ),
        )
    )


class ConversationService:
    """Everything a caller can read of, or change in, a conversation's index row."""

    async def list_page(
        self, user_id: int, db: AsyncSession, *, limit: int = 20, page_id: str | None = None
    ) -> ConversationPage:
        """One page of the caller's conversations, newest first, with the id that continues it.

        Raises:
            cursor.InvalidCursorError: The page id is not one this list handed out.
        """
        sort_key = func.coalesce(Conversation.updated_at, Conversation.created_at)
        query = _visible(user_id)
        if page_id is not None:
            when, last_id = cursor.decode(page_id)
            query = query.where(or_(sort_key < when, and_(sort_key == when, Conversation.id < last_id)))

        found = await db.execute(query.order_by(sort_key.desc(), Conversation.id.desc()).limit(limit + 1))
        rows = found.all()
        page = rows[:limit]
        next_page_id = None
        if len(rows) > limit and page:
            last = page[-1][0]
            next_page_id = cursor.encode(last.updated_at or last.created_at, last.id)

        return ConversationPage(items=[_read(row[0], user_id, row[1], row[2]) for row in page], next_page_id=next_page_id)

    async def batch_get(self, ids: list[UUID], user_id: int, db: AsyncSession) -> list[ConversationRead | None]:
        """The conversations asked for, in the order asked, with null where the caller may not see one."""
        wanted = [str(identifier) for identifier in ids]
        if not wanted:
            return []

        found = await db.execute(_visible(user_id).where(Conversation.id.in_(wanted)))
        by_id = {row[0].id: _read(row[0], user_id, row[1], row[2]) for row in found}

        return [by_id.get(identifier) for identifier in wanted]

    async def update(
        self, conversation_id: str, user_id: int, payload: ConversationUpdate, db: AsyncSession
    ) -> ConversationRead:
        """Rename the conversation or replace its tags.

        Raises:
            ConversationNotFoundError: The conversation is gone, or the caller may not see it.
            ReadOnlyConversationError: The caller may read it but not change it.
        """
        access = await authorize(db, conversation_id, user_id, lock=True)
        if access is None:
            raise ConversationNotFoundError()

        if not access.can_write:
            raise ReadOnlyConversationError()

        changes = payload.model_dump(exclude_unset=True)
        if changes:
            await db.execute(
                update(Conversation).where(Conversation.id == conversation_id).values(**changes, updated_at=datetime.now(UTC))
            )
            await db.commit()

        row = (
            await db.execute(
                _visible(user_id).where(Conversation.id == conversation_id).execution_options(populate_existing=True)
            )
        ).one_or_none()
        if row is None:
            raise ConversationNotFoundError()

        return _read(row[0], user_id, row[1], row[2])
