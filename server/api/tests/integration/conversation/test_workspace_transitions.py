"""Workspace transitions and authorization use independent, real PostgreSQL transactions."""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime
from typing import Any
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from crudauth import Principal
from sqlalchemy import delete, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker
from starlette.responses import Response

from src.modules.common.utils.error_handler import map_exception
from src.modules.conversation.deletion import remove
from src.modules.conversation.exceptions import ConversationNotFoundError, ProjectMemoryMountConflictError
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.move import move
from src.modules.conversation.reservation import reserve
from src.modules.conversation.runtime import stop_runtime
from src.modules.conversation.schemas import ConversationCreate, ConversationMove, ConversationUpdate
from src.modules.conversation.service import ConversationService
from src.modules.gateway import routes
from src.modules.gateway.access import authorize
from src.modules.project.exceptions import ProjectHasConversationsError, ProjectNotFoundError
from src.modules.project.models import Project, ProjectMember
from src.modules.project.policy import lock_projects
from src.modules.project.schemas import ProjectCreate
from src.modules.project.service import ProjectService
from src.modules.sandbox.models import SandboxInstance

pytestmark = pytest.mark.asyncio


def stopped():
    pytest.fail("A stopped workspace must not start or stop Docker")


async def fixture_rows(db, owner, colleague=None, *, attached=False):
    project = await ProjectService().create(ProjectCreate(name="Workspace transition"), owner, db)
    if colleague:
        db.add(ProjectMember(project_id=project.id, user_id=colleague, role="maintainer"))
    cid = str(uuid4())
    db.add(Conversation(id=cid, owner_id=owner, project_id=project.id if attached else None))
    await db.commit()
    return project.id, cid


async def blocked(db, pid):
    async with asyncio.timeout(10):
        while not await db.scalar(text("select cardinality(pg_blocking_pids(:pid)) > 0"), {"pid": pid}):
            await asyncio.sleep(0.01)


@pytest.mark.parametrize("operation", ["reserve", "move"])
@pytest.mark.parametrize("first", ["delete", "attach"])
async def test_project_deletion_serializes_with_new_references(
    operation, first, db_session, test_db_engine, test_user, tmp_path
):
    owner = test_user["id"]
    pid, cid = await fixture_rows(db_session, owner)
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def attach(db):
        if operation == "reserve":
            request = ConversationCreate(project_id=pid, tags={"acpserver": "codex"})
            await reserve(db, owner, request, max_live=8, max_per_user=8)
        else:
            await move(db, cid, owner, ConversationMove(from_project_id=None, project_id=pid), stopped, str(tmp_path))

    async def delete(db):
        await ProjectService().delete(pid, owner, db)

    async with sessions() as leader, sessions() as follower:
        await lock_projects(leader, {pid})
        backend = await follower.scalar(text("select pg_backend_pid()"))
        first_op, second_op = (delete, attach) if first == "delete" else (attach, delete)
        task = asyncio.create_task(second_op(follower))
        try:
            await blocked(db_session, backend)
            await first_op(leader)
            with pytest.raises(ProjectNotFoundError if first == "delete" else ProjectHasConversationsError):
                await task
        finally:
            await leader.rollback()
            await asyncio.gather(task, return_exceptions=True)
    archived = await db_session.scalar(select(Project.is_deleted).where(Project.id == pid))
    references = list(await db_session.scalars(select(Conversation.id).where(Conversation.project_id == pid)))
    assert archived == (first == "delete")
    assert len(references) == (0 if archived else 1)


@pytest.mark.parametrize("operation", ["rename", "delete", "stop", "lease"])
async def test_waiting_operations_follow_the_committed_workspace(
    operation, db_session, test_db_engine, test_user, test_user_2, tmp_path, monkeypatch
):
    owner, colleague = test_user["id"], test_user_2["id"]
    pid, cid = await fixture_rows(db_session, owner, colleague, attached=True)
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)
    async with sessions() as moving, sessions() as writing:
        await moving.scalar(select(Conversation.id).where(Conversation.id == cid).with_for_update())
        backend = await writing.scalar(text("select pg_backend_pid()"))
        action: Coroutine[Any, Any, object]
        if operation == "rename":
            action = ConversationService().update(cid, colleague, ConversationUpdate(title="Team title"), writing)
        elif operation == "delete":
            action = remove(writing, cid, colleague, driver=Mock())
        elif operation == "stop":
            action = stop_runtime(writing, cid, colleague, Mock())
        else:
            monkeypatch.setattr(routes, "local_session", lambda: writing)
            action = routes._lease(cid, Principal(user_id=colleague), "POST")
        task = asyncio.create_task(action)
        try:
            await blocked(db_session, backend)
            await move(moving, cid, owner, ConversationMove(from_project_id=pid, project_id=None), stopped, str(tmp_path))
            if operation == "lease":
                response = await task
                assert isinstance(response, Response) and response.status_code == 404
            else:
                with pytest.raises(ConversationNotFoundError):
                    await task
        finally:
            await moving.rollback()
            await asyncio.gather(task, return_exceptions=True)
    row = await db_session.get(Conversation, cid, populate_existing=True)
    assert row.project_id is None and not row.is_deleted and row.title is None


async def test_archived_project_history_is_private_and_can_be_moved_out(db_session, test_user, test_user_2, tmp_path):
    owner, colleague = test_user["id"], test_user_2["id"]
    pid, cid = await fixture_rows(db_session, owner, colleague, attached=True)
    await db_session.execute(update(Project).where(Project.id == pid).values(is_deleted=True, deleted_at=datetime.now(UTC)))
    await db_session.commit()
    service = ConversationService()
    (owned,) = await service.batch_get([UUID(cid)], owner, db_session)
    assert owned and owned.can_move and owned.can_write and owned.project_id == pid
    assert await service.batch_get([UUID(cid)], colleague, db_session) == [None]
    assert (await service.list_page(colleague, db_session)).items == []
    assert await authorize(db_session, cid, colleague) is None
    access = await authorize(db_session, cid, owner)
    assert access is not None and access.can_write
    destination = ConversationMove(from_project_id=pid, project_id=None)
    with pytest.raises(ConversationNotFoundError):
        await move(db_session, cid, colleague, destination, stopped, str(tmp_path))
    await move(db_session, cid, owner, destination, stopped, str(tmp_path))
    assert (await db_session.get(Conversation, cid, populate_existing=True)).project_id is None
    with pytest.raises(ProjectNotFoundError):
        await move(db_session, cid, owner, ConversationMove(from_project_id=None, project_id=pid), stopped, str(tmp_path))


async def test_gateway_only_leases_allowed_requests_after_role_change(
    db_session, test_db_engine, test_user, test_user_2, monkeypatch
):
    owner, colleague = test_user["id"], test_user_2["id"]
    pid, cid = await fixture_rows(db_session, owner, colleague, attached=True)
    db_session.add(SandboxInstance(conversation_id=cid, state="running", endpoint="http://engine", lease_generation=0))
    await db_session.commit()
    monkeypatch.setattr(routes, "local_session", async_sessionmaker(test_db_engine, expire_on_commit=False))
    principal = Principal(user_id=colleague)
    granted = await routes._lease(cid, principal, "POST")
    assert not isinstance(granted, Response)
    _, first = granted
    assert first is not None and first.lease_generation == 1
    await db_session.execute(
        update(ProjectMember).where(ProjectMember.project_id == pid, ProjectMember.user_id == colleague).values(role="viewer")
    )
    await db_session.commit()
    denied = await routes._lease(cid, principal, "POST")
    assert isinstance(denied, Response) and denied.status_code == 403
    reading = await routes._lease(cid, principal, "GET")
    assert not isinstance(reading, Response)
    access, second = reading
    assert not access.can_write and second is not None and second.lease_generation == 2


async def test_creator_follows_current_membership_in_an_active_project(db_session, test_user):
    owner = test_user["id"]
    pid, cid = await fixture_rows(db_session, owner, attached=True)
    membership = (ProjectMember.project_id == pid, ProjectMember.user_id == owner)
    await db_session.execute(update(ProjectMember).where(*membership).values(role="viewer"))
    await db_session.commit()
    access = await authorize(db_session, cid, owner)
    [visible] = await ConversationService().batch_get([UUID(cid)], owner, db_session)
    assert access and not access.can_write
    assert visible and not visible.can_write and not visible.can_move
    await db_session.execute(delete(ProjectMember).where(*membership))
    await db_session.commit()
    assert await authorize(db_session, cid, owner) is None
    assert await ConversationService().batch_get([UUID(cid)], owner, db_session) == [None]
    assert not (await ConversationService().list_page(owner, db_session)).items


async def test_a_file_at_the_memory_mount_parent_preserves_the_workspace(db_session, test_user, tmp_path):
    owner = test_user["id"]
    pid, cid = await fixture_rows(db_session, owner)
    await db_session.execute(update(Conversation).where(Conversation.id == cid).values(injected={"sandbox": {"memory": True}}))
    await db_session.commit()
    dirs = session_dirs(str(tmp_path), cid)
    dirs.workspace.mkdir(parents=True)
    dirs.project_memory_mount.parent.write_text("existing user file")
    with pytest.raises(ProjectMemoryMountConflictError) as rejected:
        await move(db_session, cid, owner, ConversationMove(from_project_id=None, project_id=pid), stopped, str(tmp_path))
    error = map_exception(rejected.value)
    assert error.status_code == 409 and ".nexus/memory must be an empty directory" in error.detail
    assert dirs.project_memory_mount.parent.read_text() == "existing user file"
    assert (await db_session.get(Conversation, cid, populate_existing=True)).project_id is None
