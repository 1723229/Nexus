from typing import Never
from uuid import uuid4

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select

from src.infrastructure.database.health import ALEMBIC_INI
from src.modules.conversation.creation import Provisioning
from src.modules.conversation.launch import PROJECT_MEMORY_TARGET, project_memory_dir, session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.move import move
from src.modules.conversation.recovery import _restore_spec
from src.modules.conversation.schemas import ConversationMove
from src.modules.gateway.instance import acquire
from src.modules.model.personal import SETTINGS_FILE, user_dir
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import InstanceState, SandboxInstance


def _unexpected_driver() -> Never:
    raise AssertionError("Moving a stopped workspace must not use Docker")


async def test_move_prepares_project_memory_for_a_conversation_created_before_snapshots(db_session, test_user, tmp_path):
    owner = test_user["id"]
    project = Project(name="new destination", created_by=owner)
    db_session.add(project)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=project.id, user_id=owner, role="maintainer"))
    identifier = uuid4()
    row = Conversation(id=str(identifier), owner_id=owner, injected={})
    db_session.add(row)
    await db_session.flush()
    saved = SandboxInstance(conversation_id=row.id, state=InstanceState.REMOVED.value, image_digest="sha256:old")
    db_session.add(saved)
    await db_session.commit()

    data = str(tmp_path)
    home = user_dir(data, owner)
    (home / "memory").mkdir(parents=True)
    (home / SETTINGS_FILE).write_text('{"agent_settings":{"agent_context":{"load_memory":true}}}', encoding="utf-8")
    dirs = session_dirs(data, row.id)
    for directory in (dirs.memory_mount, dirs.conversations / identifier.hex, dirs.home, dirs.workspace):
        directory.mkdir(parents=True)
    await move(
        db_session, row.id, owner, ConversationMove(from_project_id=None, project_id=project.id), _unexpected_driver, data
    )

    config = Provisioning("base", data, "test-master", 2, 2)
    spec = await _restore_spec(db_session, row, saved, config)
    assert any(m.target == PROJECT_MEMORY_TARGET and m.source == str(project_memory_dir(data, project.id)) for m in spec.mounts)
    assert str(home / "memory") not in {mount.source for mount in spec.mounts}

    project.is_deleted = True
    await db_session.commit()
    archived = await _restore_spec(db_session, row, saved, config)
    assert PROJECT_MEMORY_TARGET not in {mount.target for mount in archived.mounts}
    assert str(home / "memory") not in {mount.source for mount in archived.mounts}

    await move(
        db_session, row.id, owner, ConversationMove(from_project_id=project.id, project_id=None), _unexpected_driver, data
    )
    personal = await _restore_spec(db_session, row, saved, config)
    assert PROJECT_MEMORY_TARGET not in {mount.target for mount in personal.mounts}
    assert str(home / "memory") in {mount.source for mount in personal.mounts}


async def test_upgrade_retires_existing_project_engines_with_possible_personal_memory(db_session, test_user):
    owner = test_user["id"]
    project = Project(name="legacy runtimes", created_by=owner)
    db_session.add(project)
    await db_session.flush()
    cids = []
    for project_id, snapshot, state, digest in [
        (project.id, {"sandbox": {"memory": True}}, "running", None),
        (project.id, {}, "creating", "old"),
        (project.id, {"sandbox": {"memory": False}}, "running", "old"),
        (None, {"sandbox": {"memory": True}}, "running", "old"),
        (project.id, {}, "creating", None),
    ]:
        cid = str(uuid4())
        cids.append(cid)
        db_session.add(Conversation(id=cid, owner_id=owner, injected=snapshot, project_id=project_id))
        await db_session.flush()
        db_session.add(
            SandboxInstance(conversation_id=cid, state=state, key_generation=4, image_digest=digest, endpoint="http://engine")
        )
    await db_session.commit()

    def migrate(connection):
        scripts = ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))
        with Operations.context(MigrationContext.configure(connection)):
            scripts.get_revision("741b4daece25").module.upgrade()

    await (await db_session.connection()).run_sync(migrate)
    rows = await db_session.execute(select(SandboxInstance.state, SandboxInstance.key_generation).order_by(SandboxInstance.id))
    assert rows.all() == [("stopping", 5), ("stopping", 5), ("running", 4), ("running", 4), ("stopping", 5)]
    hidden = await db_session.execute(select(Conversation.id, Conversation.deleted_at).where(Conversation.is_deleted.is_(True)))
    [(unfinished, deleted_at)] = hidden.all()
    assert unfinished == cids[4] and deleted_at is not None
    assert await acquire(db_session, cids[0]) is None
