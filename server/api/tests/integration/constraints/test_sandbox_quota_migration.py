"""The migration that moves the sandbox limits into a table, run by alembic against a real Postgres.

The platform row is written by the migration from the environment it runs under, so a deployment that had set the
old variables keeps its numbers and one that had not gets the defaults.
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
BEFORE = "2dc924681f9b"
QUOTA = "4b8e2f6a1c93"
LEGACY = (
    "SANDBOX_MAX_LIVE",
    "SANDBOX_MAX_PER_USER",
    "SANDBOX_IDLE_MINUTES",
    "SANDBOX_RETAIN_DAYS",
    "SANDBOX_HOST_MAX_MEMORY_MIB",
    "SANDBOX_HOST_MAX_CPU_MILLICORES",
)


@pytest.fixture
def database():
    with PostgresContainer("postgres:16-alpine") as pg:
        host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
        yield {
            "POSTGRES_USER": pg.username,
            "POSTGRES_PASSWORD": pg.password,
            "POSTGRES_DB": pg.dbname,
            "POSTGRES_SERVER": "127.0.0.1" if host == "localhost" else host,
            "POSTGRES_PORT": str(port),
        }


def _alembic(
    database: dict[str, str], *arguments: str, legacy: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    """Alembic as a deployment runs it; ``legacy`` is the old variables it may still have in its environment."""
    environment = {key: value for key, value in os.environ.items() if key not in LEGACY}
    environment.update(
        {
            **database,
            **(legacy or {}),
            "ALEMBIC_CONFIG": str(API / "alembic.ini"),
            "PYTHONPATH": str(API),
            "ENVIRONMENT": "local",
            "LITELLM_MODE": "PRODUCTION",
        }
    )
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments], cwd=API, env=environment, capture_output=True, text=True
    )


def _upgrade(database: dict[str, str], revision: str, *, legacy: dict[str, str] | None = None) -> None:
    result = _alembic(database, "upgrade", revision, legacy=legacy)
    assert result.returncode == 0, result.stderr[-1500:]


def _downgrade(database: dict[str, str], revision: str) -> None:
    result = _alembic(database, "downgrade", revision)
    assert result.returncode == 0, result.stderr[-1500:]


def _run[T](database: dict[str, str], work: Callable[[asyncpg.Connection], Awaitable[T]]) -> T:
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


def _platform_row(database: dict[str, str]) -> dict[str, object]:
    async def read(connection: asyncpg.Connection) -> dict[str, object]:
        rows = await connection.fetch("SELECT * FROM sandbox_quota")
        assert len(rows) == 1
        return dict(rows[0])

    return _run(database, read)


def _tables(database: dict[str, str]) -> set[str]:
    async def read(connection: asyncpg.Connection) -> set[str]:
        rows = await connection.fetch("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
        return {row["table_name"] for row in rows}

    return _run(database, read)


def test_a_deployment_that_set_nothing_gets_the_defaults(database):
    _upgrade(database, QUOTA)

    row = _platform_row(database)

    assert row["scope"] == "platform"
    assert row["user_id"] is None
    assert (row["max_live"], row["max_per_user"], row["idle_minutes"], row["retain_days"]) == (8, 5, 10, 7)
    assert (row["memory_mib"], row["cpu_millicores"], row["pids_limit"]) == (None, None, None)


def test_a_deployment_that_set_the_old_variables_keeps_its_numbers(database):
    legacy = {
        "SANDBOX_MAX_LIVE": "40",
        "SANDBOX_MAX_PER_USER": "6",
        "SANDBOX_IDLE_MINUTES": "25",
        "SANDBOX_RETAIN_DAYS": "30",
        "SANDBOX_HOST_MAX_MEMORY_MIB": "3072",
        "SANDBOX_HOST_MAX_CPU_MILLICORES": "2000",
    }

    _upgrade(database, QUOTA, legacy=legacy)

    row = _platform_row(database)
    assert (row["max_live"], row["max_per_user"], row["idle_minutes"], row["retain_days"]) == (40, 6, 25, 30)
    assert (row["memory_mib"], row["cpu_millicores"]) == (3072, 2000)


@pytest.mark.parametrize("empty", ["", "   "])
def test_variables_that_are_set_but_empty_count_as_not_set(database, empty):
    """Compose passes an unset variable as an empty string."""
    _upgrade(database, QUOTA, legacy={name: empty for name in LEGACY})

    row = _platform_row(database)

    assert (row["max_live"], row["max_per_user"], row["idle_minutes"], row["retain_days"]) == (8, 5, 10, 7)
    assert (row["memory_mib"], row["cpu_millicores"]) == (None, None)


def test_a_ceiling_of_zero_in_the_old_variables_means_no_ceiling(database):
    _upgrade(database, QUOTA, legacy={"SANDBOX_HOST_MAX_MEMORY_MIB": "0", "SANDBOX_HOST_MAX_CPU_MILLICORES": "0"})

    row = _platform_row(database)

    assert (row["memory_mib"], row["cpu_millicores"]) == (None, None)


def test_a_limit_of_zero_for_users_is_kept_because_it_means_none_may_start(database):
    _upgrade(database, QUOTA, legacy={"SANDBOX_MAX_PER_USER": "0"})

    assert _platform_row(database)["max_per_user"] == 0


def test_a_value_the_table_would_refuse_stops_the_migration_and_leaves_no_table(database):
    _upgrade(database, BEFORE)

    failed = _alembic(database, "upgrade", QUOTA, legacy={"SANDBOX_IDLE_MINUTES": "0"})

    assert failed.returncode != 0
    assert "sandbox_quota" not in _tables(database)


def test_a_number_that_is_not_a_number_stops_the_migration(database):
    _upgrade(database, BEFORE)

    failed = _alembic(database, "upgrade", QUOTA, legacy={"SANDBOX_MAX_LIVE": "many"})

    assert failed.returncode != 0
    assert "sandbox_quota" not in _tables(database)


def test_downgrading_drops_the_table_and_upgrading_again_writes_a_fresh_row(database):
    _upgrade(database, QUOTA, legacy={"SANDBOX_MAX_LIVE": "12"})

    _downgrade(database, BEFORE)
    assert "sandbox_quota" not in _tables(database)
    _upgrade(database, QUOTA)

    row = _platform_row(database)
    assert row["max_live"] == 8


def test_the_table_refuses_a_second_platform_row_and_a_row_that_breaks_its_rules(database):
    _upgrade(database, QUOTA)

    async def attempt(connection: asyncpg.Connection) -> list[str]:
        refused = []
        for statement in (
            "INSERT INTO sandbox_quota (scope, created_at) VALUES ('platform', now())",
            "INSERT INTO sandbox_quota (scope, memory_mib, created_at) VALUES ('platform', 0, now())",
            "INSERT INTO sandbox_quota (scope, user_id, created_at) VALUES ('user', NULL, now())",
        ):
            try:
                await connection.execute(statement)
            except (asyncpg.UniqueViolationError, asyncpg.CheckViolationError) as error:
                refused.append(type(error).__name__)
        return refused

    assert _run(database, attempt) == ["UniqueViolationError", "CheckViolationError", "CheckViolationError"]
    assert _platform_row(database)["max_live"] == 8


def test_capacity_upgrade_keeps_the_platform_quota_and_existing_audit(database):
    previous = "f2b9a7d4136c"
    _upgrade(database, previous, legacy={"SANDBOX_MAX_LIVE": "12"})

    async def seed(connection: asyncpg.Connection) -> None:
        await connection.execute("INSERT INTO sandbox_event (kind, actor_type, detail) VALUES ('created', 'system', '{}')")

    async def read_events(connection: asyncpg.Connection) -> list[str]:
        rows = await connection.fetch("SELECT kind FROM sandbox_event ORDER BY id")
        return [row["kind"] for row in rows]

    _run(database, seed)
    _upgrade(database, "59ebad340c21")
    row = _platform_row(database)
    assert (row["max_live"], row["planning_memory_mib"], row["reserve_percent"]) == (12, 768, 20)
    assert _run(database, read_events) == ["created"]

    _downgrade(database, previous)

    assert "planning_memory_mib" not in _platform_row(database)
    assert _platform_row(database)["max_live"] == 12
    assert _run(database, read_events) == ["created"]
