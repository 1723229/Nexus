"""The conversation list, batch read and update, decided on a real Postgres."""

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.modules.conversation.cursor import InvalidCursorError
from src.modules.conversation.exceptions import ConversationNotFoundError
from src.modules.conversation.models import Conversation
from src.modules.conversation.schemas import ConversationUpdate
from src.modules.conversation.service import ConversationService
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


async def test_the_list_holds_only_what_the_caller_made(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    me, other = test_user["id"], test_user_2["id"]
    shared = await a_project(db_session, other, "shared")
    elsewhere = await a_project(db_session, other, "elsewhere")
    await accepted(db_session, ProjectMember(project_id=shared, user_id=me, role="viewer"))

    mine = await a_conversation(db_session, me, BASE)
    owned_project = await a_conversation(db_session, me, BASE, project=shared)
    theirs = await a_conversation(db_session, other, BASE)
    in_my_project = await a_conversation(db_session, other, BASE, project=shared)
    in_another = await a_conversation(db_session, other, BASE, project=elsewhere)
    gone = await a_conversation(db_session, me, BASE)
    await db_session.execute(update(Conversation).where(Conversation.id == gone).values(is_deleted=True))
    await db_session.commit()

    seen = set(await listed_ids(db_session, me))

    assert seen == {mine, owned_project}
    assert [item.id for item in (await SERVICE.list_page(me, db_session, project_id=shared)).items] == [owned_project]
    assert [item.id for item in (await SERVICE.list_page(me, db_session, project_id="none")).items] == [mine]
    assert not seen & {theirs, in_my_project, in_another, gone}


async def test_project_filter_precedes_the_page_limit_and_cursor(db_session, test_user, test_user_2):
    owner, colleague = test_user["id"], test_user_2["id"]
    project = await a_project(db_session, owner)
    first = await a_conversation(db_session, owner, BASE + timedelta(minutes=2), project=project)
    last = await a_conversation(db_session, owner, BASE, project=project)
    await a_conversation(db_session, owner, BASE + timedelta(minutes=3))
    await a_conversation(db_session, colleague, BASE + timedelta(minutes=1), project=project)
    page = await SERVICE.list_page(owner, db_session, project_id=project, limit=1)
    assert [item.id for item in page.items] == [first] and page.next_page_id
    page = await SERVICE.list_page(owner, db_session, project_id=project, limit=1, page_id=page.next_page_id)
    assert [item.id for item in page.items] == [last] and page.next_page_id is None


async def test_a_list_item_omits_internal_agent_configuration(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    await a_conversation(
        db_session,
        owner,
        BASE,
        agent_kind="codex",
        model="a-model",
        title="Hello",
        tags={"pinned": "true", "agentprofileid": "old-id", "acpserver": "codex"},
    )

    item = (await SERVICE.list_page(owner, db_session)).items[0]

    assert item.model == "a-model"
    assert "agent" not in item.model_dump() and "codex" not in item.model_dump_json()
    assert (item.title, item.tags, item.execution_status) == ("Hello", {"pinned": "true"}, "idle")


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
    assert renamed.tags == {"pinned": "true"}

    replaced = await SERVICE.update(identifier, owner, ConversationUpdate(tags={"archived": "true"}), db_session)

    assert replaced.tags == {"archived": "true"}
    assert replaced.title == "T"


async def test_an_update_that_names_nothing_leaves_the_row_as_it_was(db_session: AsyncSession, test_user: dict):
    owner = test_user["id"]
    identifier = await a_conversation(db_session, owner, BASE, title="Same")

    unchanged = await SERVICE.update(identifier, owner, ConversationUpdate(), db_session)

    assert (unchanged.title, unchanged.updated_at) == ("Same", BASE)


async def test_first_message_title_is_saved_once_without_reordering_history(db_session, test_user):
    owner = test_user["id"]
    older = await a_conversation(db_session, owner, BASE)
    newer = await a_conversation(db_session, owner, BASE + timedelta(hours=1), fallback_title="新问题")

    first = await SERVICE.update(older, owner, ConversationUpdate(fallback_title="  原始问题  "), db_session)
    repeat = await SERVICE.update(older, owner, ConversationUpdate(fallback_title="后续提问"), db_session)

    assert (first.title, first.fallback_title, first.updated_at) == ("原始问题", "原始问题", BASE)
    assert (repeat.title, repeat.fallback_title, repeat.updated_at) == ("原始问题", "原始问题", BASE)
    assert await listed_ids(db_session, owner) == [newer, older]


async def test_first_message_title_and_concurrent_rename_do_not_overwrite_the_rename(
    test_db_engine, db_session, test_user, test_user_2
):
    owner = test_user["id"]
    conversation_id = await a_conversation(db_session, owner, BASE)
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def write(payload: ConversationUpdate):
        async with sessions() as db:
            return await SERVICE.update(conversation_id, owner, payload, db)

    await asyncio.gather(
        write(ConversationUpdate(title="手动标题")),
        write(ConversationUpdate(fallback_title="临时标题")),
    )
    async with sessions() as db:
        (row,) = await SERVICE.batch_get([uuid.UUID(conversation_id)], owner, db)
        assert row is not None and (row.title, row.fallback_title) == ("手动标题", None)
        with pytest.raises(ConversationNotFoundError):
            await SERVICE.update(conversation_id, test_user_2["id"], ConversationUpdate(fallback_title="其他用户"), db)


async def test_concurrent_first_message_titles_keep_a_single_winner(test_db_engine, db_session, test_user):
    owner = test_user["id"]
    conversation_id = await a_conversation(db_session, owner, BASE)
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def write(title: str):
        async with sessions() as db:
            return await SERVICE.update(conversation_id, owner, ConversationUpdate(fallback_title=title), db)

    first, second = await asyncio.gather(write("文件名"), write("首条提问"))
    assert first.title == first.fallback_title == second.title == second.fallback_title
    assert first.title in {"文件名", "首条提问"}


async def test_a_stranger_is_told_the_conversation_does_not_exist(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    identifier = await a_conversation(db_session, test_user["id"], BASE, title="Mine")

    with pytest.raises(ConversationNotFoundError):
        await SERVICE.update(identifier, test_user_2["id"], ConversationUpdate(title="Taken"), db_session)

    row = await db_session.get(Conversation, identifier, populate_existing=True)
    assert row is not None and row.title == "Mine"


@pytest.mark.parametrize("role", ["member", "viewer", "maintainer"])
async def test_project_roles_do_not_grant_conversation_access(db_session, test_user, test_user_2, role):
    owner, colleague = test_user["id"], test_user_2["id"]
    project = await a_project(db_session, owner)
    await accepted(db_session, ProjectMember(project_id=project, user_id=colleague, role=role))
    cid = await a_conversation(db_session, owner, BASE, project=project)
    assert not await listed_ids(db_session, colleague)
    assert await SERVICE.batch_get([uuid.UUID(cid)], colleague, db_session) == [None]
    with pytest.raises(ConversationNotFoundError):
        await SERVICE.update(cid, colleague, ConversationUpdate(title="Taken"), db_session)
