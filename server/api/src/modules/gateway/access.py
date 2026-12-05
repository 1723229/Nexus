"""Who may reach a conversation through the gateway, and whether they may change it.

The creator controls a personal conversation. In an active project the caller's current
membership governs access, including the creator's. Only the creator may recover archived history.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..conversation.models import Conversation
from ..project.models import Project, ProjectMemberRole
from ..project.policy import RANK, role_of

OWNER = "owner"


@dataclass(frozen=True)
class Access:
    """What one account may do with one conversation."""

    role: str
    can_write: bool
    owns_project_conversation: bool = False


async def authorize(
    db: AsyncSession, conversation_id: str, user_id: int, *, scoped: bool = False, lock: bool = False
) -> Access | None:
    """The caller's access to the conversation, or ``None`` when it must answer 404."""
    query = (
        select(Conversation.owner_id, Conversation.project_id, Project.is_deleted)
        .outerjoin(Project, Project.id == Conversation.project_id)
        .where(Conversation.id == conversation_id, Conversation.is_deleted.is_(False))
    )
    if scoped:
        query = query.where(Conversation.injected["schedule_tools"].as_boolean().is_not(True))
    if lock:
        query = query.with_for_update(of=Conversation)
    found = await db.execute(query)
    row = found.one_or_none()
    if row is None:
        return None

    owner_id, project_id, archived = row
    if project_id is None or archived:
        return Access(role=OWNER, can_write=True) if owner_id == user_id else None

    held = await role_of(db, project_id, user_id, lock=lock)
    if held is None:
        return None

    can_write = RANK[held] >= RANK[ProjectMemberRole.MEMBER.value]
    return Access(role=held, can_write=can_write, owns_project_conversation=owner_id == user_id)
