"""Workspace transitions and authorization use independent, real PostgreSQL transactions."""

import asyncio
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker

from src.modules.conversation.launch import session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.reservation import reserve
from src.modules.conversation.schemas import ConversationCreate, ConversationUpdate
from src.modules.conversation.service import ConversationService
from src.modules.gateway.access import authorize
from src.modules.project.exceptions import ProjectHasConversationsError, ProjectNotFoundError
from src.modules.project.models import Project, ProjectMember
from src.modules.project.policy import lock_projects
from src.modules.project.schemas import ProjectCreate
from src.modules.project.service import ProjectService
from src.modules.sandbox.models import SandboxInstance
from tests.model_routing import seed_selection, selection_identity

pytestmark = pytest.mark.asyncio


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
    selection = await seed_selection(db_session, owner, "test-master")
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def attach(db):
        if operation == "reserve":
            request = ConversationCreate(project_id=pid)
            await reserve(db, owner, request, max_live=8, max_per_user=8, identity=selection_identity(selection))
        else:
            await ConversationService().update(cid, owner, ConversationUpdate(project_id=pid), db)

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


async def test_creator_retains_history_after_leaving_project(db_session, test_user, test_user_2):
    owner, colleague = test_user["id"], test_user_2["id"]
    pid, _ = await fixture_rows(db_session, colleague, owner)
    cid = str(uuid4())
    db_session.add(Conversation(id=cid, owner_id=owner, project_id=pid))
    await db_session.commit()
    await ProjectService().remove_member(pid, colleague, owner, db_session)
    service = ConversationService()
    authorized = await authorize(db_session, cid, owner)
    assert authorized is not None and authorized.owner_id == owner
    assert await authorize(db_session, cid, colleague) is None
    [visible] = await service.batch_get([UUID(cid)], owner, db_session)
    assert visible and visible.can_write and visible.can_move
    assert (await service.list_page(owner, db_session, project_id=pid)).items == []
    assert [item.id for item in (await service.list_page(owner, db_session, project_id="none")).items] == [cid]
    assert await service.batch_get([UUID(cid)], colleague, db_session) == [None]
    assert (await service.update(cid, owner, ConversationUpdate(project_id=None), db_session)).project_id is None


async def test_project_patch_preserves_the_running_sandbox_and_user_files(db_session, test_user, tmp_path):
    owner = test_user["id"]
    pid, cid = await fixture_rows(db_session, owner)
    instance = SandboxInstance(conversation_id=cid, state="running", endpoint="http://engine", key_generation=5)
    db_session.add(instance)
    await db_session.execute(update(Conversation).where(Conversation.id == cid).values(injected={"schedule_tools": True}))
    await db_session.commit()
    dirs = session_dirs(str(tmp_path), cid)
    dirs.workspace.mkdir(parents=True)
    (dirs.workspace / ".nexus").write_text("existing user file")
    for destination in (pid, None):
        changed = await ConversationService().update(cid, owner, ConversationUpdate(project_id=destination), db_session)
        assert changed.project_id == destination
        await db_session.refresh(instance)
        assert (instance.state, instance.key_generation, instance.endpoint) == ("running", 5, "http://engine")
        assert (await db_session.get(Conversation, cid)).injected == {"schedule_tools": True}
        assert (dirs.workspace / ".nexus").read_text() == "existing user file"
