"""The sweep removes the directories of long-deleted conversations and projects, and nothing else."""

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.config.settings import settings
from src.modules.conversation.cleanup import remove_expired
from src.modules.conversation.models import Conversation
from src.modules.conversation.tasks import remove_expired_directories
from src.modules.project.models import Project
from src.modules.sandbox.models import SandboxEvent, SandboxInstance, SandboxQuota

RETENTION = timedelta(days=7)
OLD = timedelta(days=8)
RECENT = timedelta(days=1)


async def _conversation(
    db: AsyncSession,
    owner: int,
    *,
    deleted_ago: timedelta | None = None,
    project: int | None = None,
    instance: str | None = None,
) -> str:
    identifier = str(uuid.uuid4())
    db.add(Conversation(id=identifier, owner_id=owner, project_id=project))
    await db.commit()
    if deleted_ago is not None:
        await db.execute(
            update(Conversation)
            .where(Conversation.id == identifier)
            .values(is_deleted=True, deleted_at=datetime.now(UTC) - deleted_ago)
        )
        await db.commit()
    if instance is not None:
        db.add(SandboxInstance(conversation_id=identifier, state=instance))
        await db.commit()

    return identifier


async def _project(db: AsyncSession, owner: int, *, deleted_ago: timedelta | None = None) -> int:
    project = Project(name=f"sweep-{uuid.uuid4().hex[:8]}", created_by=owner)
    db.add(project)
    await db.commit()
    if deleted_ago is not None:
        await db.execute(
            update(Project).where(Project.id == project.id).values(is_deleted=True, deleted_at=datetime.now(UTC) - deleted_ago)
        )
        await db.commit()

    return int(project.id)


def _session_dir(data: Path, identifier: str) -> Path:
    workspace = data / "sessions" / identifier / "workspace"
    workspace.mkdir(parents=True)
    (workspace / "file.txt").write_text("kept or gone")

    return data / "sessions" / identifier


def _project_dir(data: Path, project: int) -> Path:
    memory = data / "projects" / str(project) / "memory"
    memory.mkdir(parents=True)
    (memory / "MEMORY.md").write_text("kept or gone")

    return data / "projects" / str(project)


async def test_a_conversation_deleted_before_the_retention_period_loses_its_directory(
    db_session: AsyncSession, test_user: dict, tmp_path: Path
):
    old = await _conversation(db_session, test_user["id"], deleted_ago=OLD)
    path = _session_dir(tmp_path, old)

    swept = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert swept.sessions == [old]
    assert swept.failed == []
    assert not path.exists()
    assert (tmp_path / "sessions").is_dir()


async def test_a_recent_deletion_a_live_conversation_and_a_stranger_keep_their_directories(
    db_session: AsyncSession, test_user: dict, tmp_path: Path
):
    recent = await _conversation(db_session, test_user["id"], deleted_ago=RECENT)
    live = await _conversation(db_session, test_user["id"])
    unknown = str(uuid.uuid4())
    kept = [_session_dir(tmp_path, name) for name in (recent, live, unknown)]
    (tmp_path / "sessions" / "notes").mkdir()

    swept = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert swept.sessions == []
    assert all(path.is_dir() for path in kept)
    assert (tmp_path / "sessions" / "notes").is_dir()


async def test_an_old_deletion_whose_container_may_still_mount_the_directory_is_kept(
    db_session: AsyncSession, test_user: dict, tmp_path: Path
):
    held = {}
    for state in ("creating", "running", "stopping"):
        identifier = await _conversation(db_session, test_user["id"], deleted_ago=OLD, instance=state)
        held[state] = _session_dir(tmp_path, identifier)
    gone = await _conversation(db_session, test_user["id"], deleted_ago=OLD, instance="removed")
    gone_path = _session_dir(tmp_path, gone)

    swept = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert swept.sessions == [gone]
    assert not gone_path.exists()
    assert all(path.is_dir() for path in held.values())


async def test_a_link_named_like_an_id_is_left_alone_and_so_is_what_it_points_at(
    db_session: AsyncSession, test_user: dict, tmp_path: Path
):
    old = await _conversation(db_session, test_user["id"], deleted_ago=OLD)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.txt").write_text("do not touch")
    (tmp_path / "sessions").mkdir()
    (tmp_path / "sessions" / old).symlink_to(outside, target_is_directory=True)

    swept = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert swept.sessions == []
    assert (outside / "precious.txt").read_text() == "do not touch"
    assert (tmp_path / "sessions" / old).is_symlink()


async def test_a_data_volume_with_nothing_on_it_sweeps_nothing(db_session: AsyncSession, tmp_path: Path):
    swept = await remove_expired(db_session, str(tmp_path / "absent"), retention=RETENTION)

    assert swept.sessions == []
    assert swept.projects == []
    assert swept.failed == []


async def test_a_project_deleted_before_the_retention_period_loses_its_memory(
    db_session: AsyncSession, test_user: dict, tmp_path: Path
):
    old = await _project(db_session, test_user["id"], deleted_ago=OLD)
    recent = await _project(db_session, test_user["id"], deleted_ago=RECENT)
    live = await _project(db_session, test_user["id"])
    paths = {name: _project_dir(tmp_path, name) for name in (old, recent, live)}
    (tmp_path / "projects" / "notes").mkdir()
    (tmp_path / "projects" / "0").mkdir()

    swept = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert swept.projects == [old]
    assert not paths[old].exists()
    assert paths[recent].is_dir()
    assert paths[live].is_dir()
    assert (tmp_path / "projects" / "notes").is_dir()
    assert (tmp_path / "projects" / "0").is_dir()


async def test_a_deleted_project_keeps_its_memory_while_a_conversation_of_it_is_alive_or_holds_a_container(
    db_session: AsyncSession, test_user: dict, tmp_path: Path
):
    with_live = await _project(db_session, test_user["id"], deleted_ago=OLD)
    await _conversation(db_session, test_user["id"], project=with_live)
    with_container = await _project(db_session, test_user["id"], deleted_ago=OLD)
    await _conversation(db_session, test_user["id"], project=with_container, deleted_ago=OLD, instance="running")
    finished = await _project(db_session, test_user["id"], deleted_ago=OLD)
    await _conversation(db_session, test_user["id"], project=finished, deleted_ago=OLD, instance="removed")
    paths = {name: _project_dir(tmp_path, name) for name in (with_live, with_container, finished)}

    swept = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert swept.projects == [finished]
    assert not paths[finished].exists()
    assert paths[with_live].is_dir()
    assert paths[with_container].is_dir()


async def test_a_second_sweep_has_nothing_left_to_do(db_session: AsyncSession, test_user: dict, tmp_path: Path):
    old = await _conversation(db_session, test_user["id"], deleted_ago=OLD)
    _session_dir(tmp_path, old)
    project = await _project(db_session, test_user["id"], deleted_ago=OLD)
    _project_dir(tmp_path, project)

    first = await remove_expired(db_session, str(tmp_path), retention=RETENTION)
    second = await remove_expired(db_session, str(tmp_path), retention=RETENTION)

    assert first.sessions == [old]
    assert first.projects == [project]
    assert second.sessions == []
    assert second.projects == []


async def test_cleanup_records_directory_removals_and_expires_only_old_audit_rows(
    db_session: AsyncSession, test_user: dict, tmp_path: Path, monkeypatch
):
    monkeypatch.setattr(settings, "SANDBOX_DATA_DIR", str(tmp_path))
    db_session.add(SandboxQuota(scope="platform", retain_days=2))
    expired, retained = SandboxEvent(kind="created", actor_type="system"), SandboxEvent(kind="created", actor_type="system")
    expired.created_at = datetime.now(UTC) - timedelta(days=31)
    retained.created_at = datetime.now(UTC) - timedelta(days=29)
    db_session.add_all((expired, retained))
    await db_session.commit()
    old = _session_dir(tmp_path, await _conversation(db_session, test_user["id"], deleted_ago=timedelta(days=3)))
    recent = _session_dir(tmp_path, await _conversation(db_session, test_user["id"], deleted_ago=RECENT))

    assert await remove_expired_directories(db_session) == 1
    assert not old.exists()
    assert recent.is_dir()
    assert await remove_expired_directories(db_session) == 0

    events = (await db_session.scalars(select(SandboxEvent).order_by(SandboxEvent.id))).all()
    assert [event.kind for event in events] == ["created", "cleanup_removed_dirs"]
    assert events[0].id == retained.id
    assert events[1].detail == {"conversations": 1, "projects": 0}
