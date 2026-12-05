"""Who may reach a conversation through the gateway, decided on a real Postgres."""

from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.models import Conversation
from src.modules.gateway.access import OWNER, Access, authorize
from src.modules.project.models import Project, ProjectMember

pytestmark = pytest.mark.asyncio

CONVERSATION = "0e851eab6fe34f898d5a8a695b788bcd"


async def accepted(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def a_project(db: AsyncSession, owner: int, visibility: str = "private") -> int:
    return int((await accepted(db, Project(name=f"p-{owner}-{visibility}", created_by=owner, visibility=visibility))).id)


async def a_conversation(db: AsyncSession, owner: int, project: int | None = None) -> None:
    await accepted(db, Conversation(id=CONVERSATION, owner_id=owner, project_id=project))


async def test_the_creator_reaches_and_changes_their_own_conversation(db_session: AsyncSession, test_user: dict):
    await a_conversation(db_session, test_user["id"])

    assert await authorize(db_session, CONVERSATION, test_user["id"]) == Access(role=OWNER, can_write=True)


async def test_somebody_else_is_told_the_conversation_does_not_exist(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    await a_conversation(db_session, test_user["id"])

    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) is None


async def test_an_id_nobody_used_answers_the_same_as_somebody_elses(db_session: AsyncSession, test_user: dict):
    assert await authorize(db_session, CONVERSATION, test_user["id"]) is None


async def test_a_deleted_conversation_is_gone_even_for_its_creator(db_session: AsyncSession, test_user: dict):
    await a_conversation(db_session, test_user["id"])
    row = await db_session.get(Conversation, CONVERSATION)
    assert row is not None
    row.is_deleted = True
    await db_session.commit()

    assert await authorize(db_session, CONVERSATION, test_user["id"]) is None


@pytest.mark.parametrize(("role", "can_write"), [("viewer", False), ("member", True), ("maintainer", True)])
async def test_a_project_member_reaches_the_conversation_by_their_role(
    db_session: AsyncSession, test_user: dict, test_user_2: dict, role: str, can_write: bool
):
    project = await a_project(db_session, test_user["id"])
    await a_conversation(db_session, test_user["id"], project)
    await accepted(db_session, ProjectMember(project_id=project, user_id=test_user_2["id"], role=role))

    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) == Access(role=role, can_write=can_write)


async def test_somebody_outside_the_project_gets_nothing(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await a_project(db_session, test_user["id"])
    await a_conversation(db_session, test_user["id"], project)

    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) is None


async def test_a_listed_project_does_not_open_its_conversations_to_everybody(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    project = await a_project(db_session, test_user["id"], visibility="listed")
    await a_conversation(db_session, test_user["id"], project)

    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) is None


async def test_a_member_of_another_project_gets_nothing(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await a_project(db_session, test_user["id"])
    elsewhere = await a_project(db_session, test_user_2["id"])
    await a_conversation(db_session, test_user["id"], project)
    await accepted(db_session, ProjectMember(project_id=elsewhere, user_id=test_user_2["id"], role="maintainer"))

    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) is None


async def test_a_role_change_takes_effect_on_the_next_check(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await a_project(db_session, test_user["id"])
    await a_conversation(db_session, test_user["id"], project)
    member = await accepted(db_session, ProjectMember(project_id=project, user_id=test_user_2["id"], role="member"))
    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) == Access(role="member", can_write=True)

    member.role = "viewer"
    await db_session.commit()

    assert await authorize(db_session, CONVERSATION, test_user_2["id"]) == Access(role="viewer", can_write=False)
