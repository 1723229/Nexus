from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import select

from src.infrastructure.database.health import ALEMBIC_INI
from src.modules.conversation.creation import Provisioning
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.models import Conversation
from src.modules.conversation.recovery import _restore_spec
from src.modules.conversation.schemas import ConversationUpdate
from src.modules.conversation.service import ConversationService
from src.modules.gateway.instance import acquire
from src.modules.model.personal import SETTINGS_FILE, user_dir
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import InstanceState, SandboxInstance


@pytest.mark.parametrize("legacy_project", [False, True])
async def test_move_preserves_personal_memory_for_a_conversation_created_before_snapshots(
    db_session, test_user, tmp_path, legacy_project
):
    owner = test_user["id"]
    project = Project(name="new destination", created_by=owner)
    db_session.add(project)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=project.id, user_id=owner, role="maintainer"))
    identifier = uuid4()
    row = Conversation(id=str(identifier), owner_id=owner, injected={}, project_id=project.id if legacy_project else None)
    db_session.add(row)
    await db_session.flush()
    saved = SandboxInstance(conversation_id=row.id, state=InstanceState.REMOVED.value, image_digest="sha256:old")
    db_session.add(saved)
    await db_session.commit()

    data = str(tmp_path)
    home = user_dir(data, owner)
    home.mkdir(parents=True)
    if not legacy_project:
        (home / "memory").mkdir()
    (home / SETTINGS_FILE).write_text('{"agent_settings":{"agent_context":{"load_memory":true}}}', encoding="utf-8")
    dirs = session_dirs(data, row.id)
    original_mount = dirs.workspace / ".nexus" / "memory" if legacy_project else dirs.memory_mount
    for directory in (original_mount, dirs.conversations / identifier.hex, dirs.persistence, dirs.home, dirs.workspace):
        directory.mkdir(parents=True, exist_ok=True)
    config = Provisioning("base", data, "test-master", 2, 2)
    personal = await _restore_spec(db_session, row, saved, config)
    for destination in (project.id, None):
        await ConversationService().update(row.id, owner, ConversationUpdate(project_id=destination), db_session)
        spec = await _restore_spec(db_session, row, saved, config)
        assert spec == personal
        assert str(home / "memory") in {mount.source for mount in spec.mounts}
        assert "/workspace/.nexus/memory" not in {mount.target for mount in spec.mounts}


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
