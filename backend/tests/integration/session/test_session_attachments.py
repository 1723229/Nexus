"""Attachments on the real test-stack PostgreSQL: what reaches the workspace, and what is refused before anything does."""

import json
from typing import NamedTuple
from uuid import uuid4

import pytest
from crudauth import get_password_hash

from src.infrastructure.acp.workspace import LocalWorkspace
from src.infrastructure.object_storage import MemoryObjectStorage
from src.modules.conversation.models import Conversation, ConversationMessage
from src.modules.file.service import FileService
from src.modules.project.models import Project, ProjectMember
from src.modules.session.attachments import AttachmentError, materialize, requested_file_ids
from src.modules.team.models import Team
from src.modules.user.models import User


class World(NamedTuple):
    conversation: Conversation
    other_project_id: int


async def add_user(session_factory) -> int:
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        user = User(
            name="Attach User",
            username="user-" + tag,
            email=tag + "@example.com",
            hashed_password=get_password_hash("Password123!"),
        )
        db.add(user)
        await db.commit()
        return user.id


@pytest.fixture
async def world(session_factory) -> World:
    user_id = await add_user(session_factory)
    tag = uuid4().hex[:12]
    async with session_factory() as db:
        team = Team(name="team-" + tag, created_by=user_id)
        db.add(team)
        await db.flush()
        ids = []
        for name in ("home", "away"):
            project = Project(team_id=team.id, name=f"{name}-{tag}", created_by=user_id)
            db.add(project)
            await db.flush()
            db.add(ProjectMember(project_id=project.id, user_id=user_id, role="owner"))
            ids.append(project.id)
        await db.commit()
    return World(Conversation(project_id=ids[0], created_by=user_id, title="attachments", provider="mock"), ids[1])


@pytest.fixture
def storage():
    return MemoryObjectStorage()


@pytest.fixture
def workspace(tmp_path):
    return LocalWorkspace(tmp_path / "ws")


def listing(workspace):
    return sorted(path.name for path in workspace.path.iterdir())


async def upload(session_factory, storage, user_id, project_id, filename, content):
    async with session_factory() as db:
        asset = await FileService(storage).create(project_id, user_id, filename, "text/plain", content, db)
        return asset.id


def message(files_json=None, attachments_json=None):
    return ConversationMessage(
        conversation_id=1,
        sequence=1,
        role="user",
        content="hi",
        created_by=1,
        files_json=files_json,
        attachments_json=attachments_json,
    )


async def run(session_factory, storage, workspace, world, msg):
    async with session_factory() as db:
        return await materialize(db, storage, workspace, world.conversation, msg)


async def test_named_files_land_in_the_workspace_in_the_order_listed(session_factory, storage, workspace, world):
    user, home = world.conversation.created_by, world.conversation.project_id
    project_file = await upload(session_factory, storage, user, home, "a.txt", b"first")
    personal = await upload(session_factory, storage, user, None, "b.txt", b"second")
    msg = message(json.dumps([{"file_id": personal}]), json.dumps([{"fileId": str(project_file)}]))

    result = await run(session_factory, storage, workspace, world, msg)

    assert [(m.file_id, m.filename, m.path, m.size) for m in result] == [
        (personal, "b.txt", "b.txt", 6),
        (project_file, "a.txt", "a.txt", 5),
    ]
    assert (workspace.path / "a.txt").read_bytes() == b"first"
    assert (workspace.path / "b.txt").read_bytes() == b"second"
    assert result[0].as_event() == {"file_id": str(personal), "filename": "b.txt", "path": "b.txt", "bytes": 6}


async def test_a_file_named_twice_is_written_once(session_factory, storage, workspace, world):
    user, home = world.conversation.created_by, world.conversation.project_id
    file_id = await upload(session_factory, storage, user, home, "a.txt", b"x")
    msg = message(json.dumps([{"id": file_id}, {"file_id": file_id}]), json.dumps([{"fileId": file_id}]))

    result = await run(session_factory, storage, workspace, world, msg)

    assert [m.file_id for m in result] == [file_id]
    assert listing(workspace) == ["a.txt"]


async def test_two_files_with_one_name_get_two_names_in_the_workspace(session_factory, storage, workspace, world):
    user, home = world.conversation.created_by, world.conversation.project_id
    first = await upload(session_factory, storage, user, home, "a.txt", b"1")
    second = await upload(session_factory, storage, user, home, "a.txt", b"2")

    result = await run(
        session_factory, storage, workspace, world, message(json.dumps([{"file_id": first}, {"file_id": second}]))
    )

    assert [m.path for m in result] == ["a.txt", "a (2).txt"]
    assert [m.filename for m in result] == ["a.txt", "a.txt"]
    assert (workspace.path / "a (2).txt").read_bytes() == b"2"


async def test_a_message_that_names_no_file_writes_nothing(session_factory, storage, workspace, world):
    for msg in (message(), message("[]", "[]"), message(json.dumps([{"name": "x"}, "text", 7, None]))):
        assert await run(session_factory, storage, workspace, world, msg) == []

    assert listing(workspace) == []


def test_requested_ids_are_positive_unique_and_in_listed_order():
    entries = [{"file_id": "3"}, {"id": 3}, {"fileId": 0}, {"file_id": -2}, {"file_id": 4}, {"file_id": 3}]

    assert requested_file_ids(message(json.dumps(entries))) == [3, 4]


async def test_unreadable_metadata_and_a_file_id_that_is_no_number_are_refused_without_echoing_the_id(
    session_factory, storage, workspace, world
):
    with pytest.raises(AttachmentError, match="metadata"):
        await run(session_factory, storage, workspace, world, message("{not json"))
    with pytest.raises(AttachmentError, match="invalid file id") as caught:
        await run(session_factory, storage, workspace, world, message(json.dumps([{"file_id": "uuid-1234-secret"}])))

    assert "uuid-1234-secret" not in str(caught.value)


async def test_a_file_that_may_not_be_given_refuses_the_whole_message_and_leaves_the_workspace_empty(
    session_factory, storage, workspace, world
):
    user, home = world.conversation.created_by, world.conversation.project_id
    good = await upload(session_factory, storage, user, home, "good.txt", b"ok")
    theirs = await upload(session_factory, storage, await add_user(session_factory), None, "theirs.txt", b"no")
    away = await upload(session_factory, storage, user, world.other_project_id, "away.txt", b"no")

    with pytest.raises(AttachmentError, match="not found"):
        await run(session_factory, storage, workspace, world, message(json.dumps([{"file_id": good}, {"file_id": theirs}])))
    with pytest.raises(AttachmentError, match="does not belong"):
        await run(session_factory, storage, workspace, world, message(json.dumps([{"file_id": good}, {"file_id": away}])))
    with pytest.raises(AttachmentError, match="not found"):
        await run(session_factory, storage, workspace, world, message(json.dumps([{"file_id": good}, {"id": 2_000_000_000}])))

    assert listing(workspace) == []


async def test_an_object_missing_from_storage_refuses_the_message_before_anything_is_written(
    session_factory, storage, workspace, world
):
    user, home = world.conversation.created_by, world.conversation.project_id
    first = await upload(session_factory, storage, user, home, "a.txt", b"1")
    second = await upload(session_factory, storage, user, home, "b.txt", b"2")
    msg = message(json.dumps([{"file_id": first}, {"file_id": second}]))

    with pytest.raises(AttachmentError, match="storage"):
        await run(session_factory, MemoryObjectStorage(), workspace, world, msg)

    assert listing(workspace) == []


async def test_a_file_name_the_workspace_refuses_is_reported_by_id(session_factory, storage, workspace, world):
    user, home = world.conversation.created_by, world.conversation.project_id
    dots = await upload(session_factory, storage, user, home, "..", b"x")

    with pytest.raises(AttachmentError, match=f"attachment {dots} has a file name"):
        await run(session_factory, storage, workspace, world, message(json.dumps([{"file_id": dots}])))

    assert listing(workspace) == []
