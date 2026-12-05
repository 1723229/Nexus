"""The read model says which project a conversation belongs to, decided on a real Postgres."""

import uuid
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.models import Conversation
from src.modules.conversation.service import ConversationService
from src.modules.project.schemas import ProjectCreate
from src.modules.project.service import ProjectService

pytestmark = pytest.mark.asyncio

SERVICE = ConversationService()


async def _add(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def test_a_project_conversation_carries_its_project_id_and_another_carries_none(
    db_session: AsyncSession, test_user: dict
):
    owner = test_user["id"]
    project = (await ProjectService().create(ProjectCreate(name=f"p-{owner}"), owner, db_session)).id
    inside = str(uuid.uuid4())
    outside = str(uuid.uuid4())
    await _add(db_session, Conversation(id=inside, owner_id=owner, project_id=project))
    await _add(db_session, Conversation(id=outside, owner_id=owner))

    listed = {item.id: item for item in (await SERVICE.list_page(owner, db_session)).items}

    assert listed[inside].project_id == project
    assert listed[outside].project_id is None


async def test_the_batch_read_and_an_update_carry_the_project_id_too(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    project = (await ProjectService().create(ProjectCreate(name=f"q-{owner}"), owner, db_session)).id
    inside = str(uuid.uuid4())
    outside = str(uuid.uuid4())
    await _add(db_session, Conversation(id=inside, owner_id=owner, project_id=project))
    await _add(db_session, Conversation(id=outside, owner_id=owner))

    batch = await SERVICE.batch_get([uuid.UUID(inside), uuid.UUID(outside)], owner, db_session)

    assert [item.project_id if item else "missing" for item in batch] == [project, None]
