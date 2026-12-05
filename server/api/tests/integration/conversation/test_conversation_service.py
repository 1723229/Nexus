"""The conversation list, batch read and update, decided on a real Postgres."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.conversation.cursor import InvalidCursorError
from src.modules.conversation.exceptions import ConversationNotFoundError, ReadOnlyConversationError
from src.modules.conversation.models import Conversation
from src.modules.conversation.move import move
from src.modules.conversation.schemas import ConversationMove, ConversationUpdate
from src.modules.conversation.service import ConversationService
from src.modules.gateway.access import authorize
from src.modules.project.models import Project, ProjectMember

pytestmark = pytest.mark.asyncio

SERVICE = ConversationService()
BASE = datetime(2020, 1, 1, 12, 0, tzinfo=UTC)


async def accepted(db: AsyncSession, row: Any) -> Any:
    db.add(row)
    await db.commit()

    return row


async def a_conversation(
    db: AsyncSession, owner: int, at: datetime, project: int | None = None, identifier: str | None = None, **fields: Any
) -> str:
    conversation_id = identifier or str(uuid.uuid4())
    await accepted(db, Conversation(id=conversation_id, owner_id=owner, project_id=project, **fields))
    await db.execute(update(Conversation).where(Conversation.id == conversation_id).values(updated_at=at))
    await db.commit()

    return conversation_id


async def a_project(db: AsyncSession, owner: int, name: str = "p") -> int:
    return int((await accepted(db, Project(name=f"{name}-{owner}", created_by=owner))).id)


async def listed_ids(db: AsyncSession, user: int, limit: int = 20) -> list[str]:
    return [item.id for item in (await SERVICE.list_page(user, db, limit=limit)).items]


async def test_the_list_is_newest_first_and_a_page_continues_strictly_after_the_last_row(
    db_session: AsyncSession, test_user: dict
):
    owner = test_user["id"]
    ids = [f"{n:032x}" for n in range(1, 6)]
    stamps = [BASE, BASE + timedelta(minutes=1)] + [BASE + timedelta(minutes=2)] * 3
    for identifier, at in zip(ids, stamps, strict=True):
        await a_conversation(db_session, owner, at, identifier=identifier)

    seen: list[str] = []
    page_id = None
    pages = 0
    while True:
        page = await SERVICE.list_page(owner, db_session, limit=2, page_id=page_id)
        seen += [item.id for item in page.items]
        pages += 1
        page_id = page.next_page_id
        if page_id is None:
            break

    assert seen == [ids[4], ids[3], ids[2], ids[1], ids[0]]
    assert pages == 3


async def test_a_page_that_ends_the_list_exactly_carries_no_next_page_id(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    for minute in range(2):
        await a_conversation(db_session, owner, BASE + timedelta(minutes=minute))

    page = await SERVICE.list_page(owner, db_session, limit=2)

    assert len(page.items) == 2
    assert page.next_page_id is None


async def test_a_page_id_the_list_did_not_make_is_refused(db_session: AsyncSession, test_user: dict):
    with pytest.raises(InvalidCursorError):
        await SERVICE.list_page(test_user["id"], db_session, page_id="not-a-cursor")


async def test_the_list_holds_what_the_caller_made_and_what_their_projects_hold(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    me, other = test_user["id"], test_user_2["id"]
    shared = await a_project(db_session, other, "shared")
    elsewhere = await a_project(db_session, other, "elsewhere")
    await accepted(db_session, ProjectMember(project_id=shared, user_id=me, role="viewer"))

    mine = await a_conversation(db_session, me, BASE)
    theirs = await a_conversation(db_session, other, BASE)
    in_my_project = await a_conversation(db_session, other, BASE, project=shared)
    in_another = await a_conversation(db_session, other, BASE, project=elsewhere)
    gone = await a_conversation(db_session, me, BASE)
    await db_session.execute(update(Conversation).where(Conversation.id == gone).values(is_deleted=True))
    await db_session.commit()

    seen = set(await listed_ids(db_session, me))

    assert seen == {mine, in_my_project}
    assert not seen & {theirs, in_another, gone}


async def test_a_list_item_names_the_adapter_and_the_model(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    await a_conversation(db_session, owner, BASE, agent_kind="codex", model="a-model", title="Hello", tags={"pinned": "true"})

    item = (await SERVICE.list_page(owner, db_session)).items[0]

    assert (item.agent.kind, item.agent.acp_server, item.agent.acp_model) == ("ACPAgent", "codex", "a-model")
    assert (item.title, item.tags, item.execution_status) == ("Hello", {"pinned": "true"}, "idle")


async def test_an_unknown_model_is_null_and_never_a_made_up_name(db_session: AsyncSession, test_user: dict):
    await a_conversation(db_session, test_user["id"], BASE)

    item = (await SERVICE.list_page(test_user["id"], db_session)).items[0]

    assert item.agent.acp_model is None


async def test_the_batch_read_keeps_the_order_asked_and_answers_null_for_what_the_caller_may_not_see(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
):
    me, other = test_user["id"], test_user_2["id"]
    mine = await a_conversation(db_session, me, BASE)
    theirs = await a_conversation(db_session, other, BASE)
    unused = uuid.uuid4()

    found = await SERVICE.batch_get([uuid.UUID(theirs), uuid.UUID(mine), unused, uuid.UUID(mine)], me, db_session)

    assert [item.id if item else None for item in found] == [None, mine, None, mine]


async def test_the_batch_read_of_nothing_is_nothing(db_session: AsyncSession, test_user: dict):
    assert await SERVICE.batch_get([], test_user["id"], db_session) == []


async def test_an_update_moves_the_conversation_to_the_top_of_the_list(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    older = await a_conversation(db_session, owner, BASE)
    newer = await a_conversation(db_session, owner, BASE + timedelta(hours=1))
    assert await listed_ids(db_session, owner) == [newer, older]

    changed = await SERVICE.update(older, owner, ConversationUpdate(title="Renamed"), db_session)

    assert changed.title == "Renamed"
    assert changed.updated_at is not None and changed.updated_at > BASE + timedelta(hours=1)
    assert await listed_ids(db_session, owner) == [older, newer]


async def test_tags_are_replaced_whole_and_a_title_change_leaves_them_alone(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    identifier = await a_conversation(db_session, owner, BASE, tags={"pinned": "true", "acpserver": "claude-code"})

    renamed = await SERVICE.update(identifier, owner, ConversationUpdate(title="T"), db_session)
    assert renamed.tags == {"pinned": "true", "acpserver": "claude-code"}

    replaced = await SERVICE.update(identifier, owner, ConversationUpdate(tags={"archived": "true"}), db_session)

    assert replaced.tags == {"archived": "true"}
    assert replaced.title == "T"


async def test_an_update_that_names_nothing_leaves_the_row_as_it_was(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    identifier = await a_conversation(db_session, owner, BASE, title="Same")

    unchanged = await SERVICE.update(identifier, owner, ConversationUpdate(), db_session)

    assert (unchanged.title, unchanged.updated_at) == ("Same", BASE)


async def test_a_stranger_is_told_the_conversation_does_not_exist(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    identifier = await a_conversation(db_session, test_user["id"], BASE, title="Mine")

    with pytest.raises(ConversationNotFoundError):
        await SERVICE.update(identifier, test_user_2["id"], ConversationUpdate(title="Taken"), db_session)

    row = await db_session.get(Conversation, identifier, populate_existing=True)
    assert row is not None and row.title == "Mine"


async def test_a_viewer_may_read_but_not_rename(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await a_project(db_session, test_user["id"])
    await accepted(db_session, ProjectMember(project_id=project, user_id=test_user_2["id"], role="viewer"))
    identifier = await a_conversation(db_session, test_user["id"], BASE, project=project, title="Mine")
    assert identifier in await listed_ids(db_session, test_user_2["id"])
    [seen] = await SERVICE.batch_get([uuid.UUID(identifier)], test_user_2["id"], db_session)
    assert seen is not None and not seen.can_write and not seen.can_move

    with pytest.raises(ReadOnlyConversationError):
        await SERVICE.update(identifier, test_user_2["id"], ConversationUpdate(title="Taken"), db_session)

    row = await db_session.get(Conversation, identifier, populate_existing=True)
    assert row is not None and (row.title, row.updated_at) == ("Mine", BASE)


async def test_moving_a_private_conversation_revokes_its_schedule_tools(db_session, test_user, test_user_2, tmp_path):
    owner, viewer = test_user["id"], test_user_2["id"]
    project = await a_project(db_session, owner)
    await accepted(db_session, ProjectMember(project_id=project, user_id=owner, role="maintainer"))
    await accepted(db_session, ProjectMember(project_id=project, user_id=viewer, role="viewer"))
    cid = await a_conversation(db_session, owner, BASE, injected={"schedule_tools": True})
    assert await authorize(db_session, cid, owner, scoped=True) is None
    destination = ConversationMove(from_project_id=None, project_id=project)

    def stopped():
        pytest.fail("Moving a stopped workspace must not start Docker")

    await move(db_session, cid, owner, destination, stopped, str(tmp_path))
    await move(db_session, cid, owner, destination, stopped, str(tmp_path))
    [visible] = await SERVICE.batch_get([uuid.UUID(cid)], viewer, db_session)
    assert visible is not None and visible.project_id == project and not visible.can_write
    row = await db_session.get(Conversation, cid)
    assert row is not None and row.injected["schedule_tools"] is False
    personal = ConversationMove(from_project_id=project, project_id=None)
    with pytest.raises(ConversationNotFoundError):
        await move(db_session, cid, viewer, personal, stopped, str(tmp_path))
    await move(db_session, cid, owner, personal, stopped, str(tmp_path))
    assert await SERVICE.batch_get([uuid.UUID(cid)], viewer, db_session) == [None]
    assert not (await db_session.get(Conversation, cid)).injected["schedule_tools"]


async def test_a_project_member_who_can_write_may_rename(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    project = await a_project(db_session, test_user["id"])
    await accepted(db_session, ProjectMember(project_id=project, user_id=test_user_2["id"], role="member"))
    identifier = await a_conversation(db_session, test_user["id"], BASE, project=project)

    changed = await SERVICE.update(identifier, test_user_2["id"], ConversationUpdate(title="Team name"), db_session)

    assert changed.title == "Team name"
