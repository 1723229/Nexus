"""Access to a conversation belongs to its creator."""

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..conversation.models import Conversation


def owned_by(user_id: int) -> Select[Conversation]:
    return select(Conversation).where(Conversation.owner_id == user_id, Conversation.is_deleted.is_(False))


async def authorize(
    db: AsyncSession, conversation_id: str, user_id: int, *, scoped: bool = False, lock: bool = False
) -> Conversation | None:
    query = owned_by(user_id).where(Conversation.id == conversation_id)
    if scoped:
        query = query.where(Conversation.injected["schedule_tools"].as_boolean().is_not(True))
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)
