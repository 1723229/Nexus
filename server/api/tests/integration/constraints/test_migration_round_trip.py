"""The migrations run against a real Postgres, upward and back, with data in the tables.

``alembic`` is run as a subprocess against a database of its own, the way a deployment runs it, so what is
checked is the migration files and not the models the other tests build their tables from.
"""

import asyncio
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

import asyncpg
import pytest
from testcontainers.postgres import PostgresContainer

API = Path(__file__).resolve().parents[3]
BEFORE_STUCK = "8c671e45fa23"
STUCK = "3f6c1d8a2b47"
SCHEDULE_DISPATCH = "2dc924681f9b"


@pytest.fixture
def database():
    """A database of its own for each test, so no test depends on what another left behind."""
    with PostgresContainer("postgres:16-alpine") as pg:
        host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
        yield {
            "POSTGRES_USER": pg.username,
            "POSTGRES_PASSWORD": pg.password,
            "POSTGRES_DB": pg.dbname,
            "POSTGRES_SERVER": "127.0.0.1" if host == "localhost" else host,
            "POSTGRES_PORT": str(port),
        }


def _alembic(database: dict[str, str], *arguments: str) -> subprocess.CompletedProcess[str]:
    environment = {
        **os.environ,
        **database,
        "ALEMBIC_CONFIG": str(API / "alembic.ini"),
        "PYTHONPATH": str(API),
        "ENVIRONMENT": "local",
        "LITELLM_MODE": "PRODUCTION",
    }
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments], cwd=API, env=environment, capture_output=True, text=True
    )


def _run[T](database: dict[str, str], work: Callable[[asyncpg.Connection], Awaitable[T]]) -> T:
    """Run ``work`` on one connection to the migrated database and answer what it returned."""

    async def connected() -> T:
        connection = await asyncpg.connect(
            user=database["POSTGRES_USER"],
            password=database["POSTGRES_PASSWORD"],
            database=database["POSTGRES_DB"],
            host=database["POSTGRES_SERVER"],
            port=int(database["POSTGRES_PORT"]),
        )
        try:
            return await work(connection)
        finally:
            await connection.close()

    return asyncio.run(connected())


def _upgrade(database: dict[str, str], revision: str) -> None:
    result = _alembic(database, "upgrade", revision)
    assert result.returncode == 0, result.stderr[-2000:]


def _downgrade(database: dict[str, str], revision: str) -> None:
    result = _alembic(database, "downgrade", revision)
    assert result.returncode == 0, result.stderr[-2000:]


async def _conversation(connection: asyncpg.Connection, identifier: str, status: str) -> None:
    owner = await connection.fetchval("SELECT id FROM user_account ORDER BY id LIMIT 1")
    if owner is None:
        owner = await connection.fetchval(
            "INSERT INTO user_account (name, username, email, hashed_password, profile_image_url, is_superuser, "
            "email_verified, created_at, is_deleted) VALUES ('m', 'migrator', 'm@example.com', 'x', '', false, true, now(), "
            "false) RETURNING id"
        )
    await connection.execute(
        "INSERT INTO conversation (id, owner_id, agent_kind, execution_status, tags, metrics, injected, "
        "execution_snapshot, is_deleted, created_at) "
        "VALUES ($1, $2, 'claude-code', $3, '{}', '{}', '{}', '{}', false, now())",
        identifier,
        owner,
        status,
    )


def _insert(database: dict[str, str], identifier: str, status: str) -> None:
    _run(database, lambda connection: _conversation(connection, identifier, status))


def _statuses(database: dict[str, str], pattern: str = "%") -> dict[str, str]:
    async def read(connection: asyncpg.Connection) -> dict[str, str]:
        rows = await connection.fetch("SELECT id, execution_status FROM conversation WHERE id LIKE $1", pattern)
        return {row["id"]: row["execution_status"] for row in rows}

    return _run(database, read)


def _check_constraints(database: dict[str, str]) -> set[str]:
    async def read(connection: asyncpg.Connection) -> set[str]:
        rows = await connection.fetch(
            "SELECT conname FROM pg_constraint WHERE conrelid = 'conversation'::regclass AND contype = 'c'"
        )
        return {row["conname"] for row in rows}

    return _run(database, read)


def test_existing_schedule_jobs_and_history_survive_the_migration(database):
    _upgrade(database, STUCK)

    async def seed(connection: asyncpg.Connection) -> None:
        await _conversation(connection, "schedule-migration", "finished")
        owner = await connection.fetchval("SELECT owner_id FROM conversation WHERE id = 'schedule-migration'")
        job = await connection.fetchval(
            "INSERT INTO schedule_job (owner_id, name, cron, prompt, enabled, trigger_type, overlap_policy, timezone, "
            "created_at, is_deleted) VALUES ($1, 'legacy', '* * * * *', 'Legacy prompt', true, 'cron', 'skip', "
            "'UTC', now(), false) RETURNING id",
            owner,
        )
        await connection.execute(
            "INSERT INTO schedule_execution (job_id, tick, status, created_at, conversation_id) "
            "VALUES ($1, 'old', 'succeeded', now(), 'schedule-migration')",
            job,
        )

    async def upgraded(connection: asyncpg.Connection) -> None:
        assert tuple(await connection.fetchrow("SELECT next_run_at, prompt FROM schedule_job")) == (None, "Legacy prompt")
        assert tuple(await connection.fetchrow("SELECT dispatch_prompt, status FROM schedule_execution")) == (None, "succeeded")
        assert await connection.fetchval("SELECT to_regclass('ix_schedule_job_due') IS NOT NULL")

    async def restored(connection: asyncpg.Connection) -> None:
        assert await connection.fetchval("SELECT prompt FROM schedule_job") == "Legacy prompt"
        assert tuple(await connection.fetchrow("SELECT status, conversation_id FROM schedule_execution")) == (
            "succeeded",
            "schedule-migration",
        )
        assert await connection.fetchval("SELECT to_regclass('ix_schedule_job_due') IS NULL")
        with pytest.raises(asyncpg.UndefinedColumnError):
            await connection.fetchval("SELECT dispatch_prompt FROM schedule_execution")

    _run(database, seed)
    _upgrade(database, SCHEDULE_DISPATCH)
    _run(database, upgraded)
    _downgrade(database, STUCK)
    _run(database, restored)


def test_automation_capacity_migration_marks_only_real_linked_executions(database):
    before = "59ebad340c21"
    _upgrade(database, before)

    async def seed(connection: asyncpg.Connection) -> None:
        for identifier in ("linked-automation", "interactive-with-tag"):
            await _conversation(connection, identifier, "idle")
        owner = await connection.fetchval("SELECT owner_id FROM conversation WHERE id = 'linked-automation'")
        job = await connection.fetchval(
            "INSERT INTO schedule_job (owner_id, name, cron, prompt, enabled, trigger_type, overlap_policy, timezone, "
            "created_at, is_deleted) VALUES ($1, 'old job', '* * * * *', 'Keep prompt', true, 'cron', 'skip', "
            "'UTC', now(), false) RETURNING id",
            owner,
        )
        await connection.execute(
            "INSERT INTO schedule_execution (job_id, tick, status, created_at, conversation_id) "
            "VALUES ($1, 'old', 'running', now(), 'linked-automation')",
            job,
        )
        await connection.execute("UPDATE conversation SET injected = '{\"mcp\": []}'::jsonb")
        await connection.execute(
            "UPDATE conversation SET tags = '{\"automationid\": \"1\"}'::jsonb WHERE id = 'interactive-with-tag'"
        )

    async def marks(connection: asyncpg.Connection) -> dict[str, str | None]:
        rows = await connection.fetch("SELECT id, injected->>'scheduled' AS flag, injected->>'mcp' AS mcp FROM conversation")
        assert all(row["mcp"] == "[]" for row in rows)
        return {row["id"]: row["flag"] for row in rows}

    _run(database, seed)
    _upgrade(database, "head")
    assert _run(database, marks) == {"linked-automation": "true", "interactive-with-tag": None}
    _downgrade(database, before)
    assert _run(database, marks) == {"linked-automation": None, "interactive-with-tag": None}
    _upgrade(database, "head")
    assert _run(database, marks) == {"linked-automation": "true", "interactive-with-tag": None}


def test_stuck_can_be_stored_after_the_upgrade_and_not_before(database):
    _upgrade(database, BEFORE_STUCK)
    assert "ck_conversation_execution_status" in _check_constraints(database)
    with pytest.raises(asyncpg.CheckViolationError):
        _insert(database, "stuck-too-early", "stuck")

    _upgrade(database, STUCK)

    _insert(database, "stuck-now", "stuck")
    assert _statuses(database)["stuck-now"] == "stuck"


@pytest.mark.parametrize("status", ["idle", "running", "waiting_for_confirmation", "paused", "finished", "error", "stuck"])
def test_every_status_the_engine_reports_is_accepted(database, status):
    _upgrade(database, "head")

    _insert(database, f"accepted-{status}", status)

    assert _statuses(database)[f"accepted-{status}"] == status


@pytest.mark.parametrize("status", ["", "Stuck", "deleting", "unknown", "stuck "])
def test_a_status_that_is_not_one_of_them_is_refused(database, status):
    _upgrade(database, "head")

    with pytest.raises(asyncpg.CheckViolationError):
        _insert(database, "refused", status)

    assert _statuses(database) == {}


def test_the_downgrade_turns_stuck_back_into_error_and_restores_the_old_rule(database):
    _upgrade(database, "head")
    _insert(database, "stuck-to-error", "stuck")
    _insert(database, "finished-stays", "finished")

    _downgrade(database, BEFORE_STUCK)

    assert _statuses(database) == {"stuck-to-error": "error", "finished-stays": "finished"}
    with pytest.raises(asyncpg.CheckViolationError):
        _insert(database, "stuck-after-downgrade", "stuck")

    _upgrade(database, "head")
    _insert(database, "stuck-after-reupgrade", "stuck")
    assert _statuses(database)["stuck-after-reupgrade"] == "stuck"


def test_the_upgrade_keeps_what_was_there(database):
    _upgrade(database, BEFORE_STUCK)
    kept = {f"kept-{index}": status for index, status in enumerate(["idle", "running", "paused", "finished", "error"])}
    for identifier, status in kept.items():
        _insert(database, identifier, status)

    _upgrade(database, STUCK)

    assert _statuses(database, "kept-%") == kept


def test_project_membership_upgrade_preserves_members_and_recovers_detached_conversations(database):
    before = "746b0512aa7e"
    _upgrade(database, before)

    async def seed(connection: asyncpg.Connection) -> tuple[int, int, int]:
        await _conversation(connection, "left-project", "finished")
        departed = await connection.fetchval("SELECT owner_id FROM conversation WHERE id = 'left-project'")
        maintainer = await connection.fetchval(
            "INSERT INTO user_account (name, username, email, hashed_password, profile_image_url, is_superuser, "
            "email_verified, created_at, is_deleted) VALUES ('Admin', 'custodian', 'custodian@example.com', 'x', '', "
            "false, true, now(), false) RETURNING id"
        )
        project = await connection.fetchval(
            "INSERT INTO project (name, created_by, visibility, created_at, is_deleted) "
            "VALUES ('Legacy project', $1, 'listed', now(), false) RETURNING id",
            departed,
        )
        await connection.execute(
            "INSERT INTO project_member (project_id, user_id, role, created_at) VALUES ($1, $2, 'maintainer', now())",
            project,
            maintainer,
        )
        await connection.execute("UPDATE conversation SET project_id = $1", project)
        await _conversation(connection, "keep-project", "finished")
        await connection.execute(
            "UPDATE conversation SET project_id = $1, owner_id = $2 WHERE id = 'keep-project'", project, maintainer
        )
        return project, departed, maintainer

    project, departed, maintainer = _run(database, seed)

    async def check_rows(connection: asyncpg.Connection) -> None:
        assert await connection.fetchval("SELECT created_by FROM project WHERE id = $1", project) == maintainer
        members = await connection.fetch("SELECT user_id, role FROM project_member WHERE project_id = $1", project)
        assert [tuple(row) for row in members] == [(maintainer, "maintainer")]
        history = await connection.fetch("SELECT id, owner_id, project_id FROM conversation ORDER BY id")
        assert [tuple(row) for row in history] == [("keep-project", maintainer, project), ("left-project", departed, None)]

    async def upgraded(connection: asyncpg.Connection) -> None:
        await check_rows(connection)
        assert await connection.fetchval("SELECT to_regclass('project_join_request')") is None
        assert not await connection.fetchval(
            "SELECT EXISTS (SELECT FROM information_schema.columns WHERE table_name = 'project' AND column_name = 'visibility')"
        )

    async def downgraded(connection: asyncpg.Connection) -> None:
        await check_rows(connection)
        assert await connection.fetchval("SELECT visibility FROM project WHERE id = $1", project) == "private"
        assert await connection.fetchval("SELECT count(*) FROM project_join_request") == 0

    _upgrade(database, "head")
    _run(database, upgraded)
    _downgrade(database, before)
    _run(database, downgraded)
    _upgrade(database, "head")
    _run(database, upgraded)
