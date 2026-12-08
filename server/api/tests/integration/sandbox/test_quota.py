"""The sandbox limits an administrator sets, read from a real Postgres at the moment they are used."""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.modules.sandbox.capacity import capacity
from src.modules.sandbox.driver import RunnerInfo
from src.modules.sandbox.models import SandboxQuota
from src.modules.sandbox.quota import (
    DEFAULT_IDLE_MINUTES,
    DEFAULT_MAX_LIVE,
    DEFAULT_MAX_PER_USER,
    DEFAULT_RETAIN_DAYS,
    effective,
    limits,
)

pytestmark = pytest.mark.asyncio


async def _platform(db: AsyncSession, **values) -> SandboxQuota:
    row = SandboxQuota(scope="platform", **values)
    db.add(row)
    await db.commit()

    return row


async def _user_row(db: AsyncSession, user_id: int, **values) -> SandboxQuota:
    row = SandboxQuota(scope="user", user_id=user_id, **values)
    db.add(row)
    await db.commit()

    return row


async def test_with_no_row_at_all_the_defaults_apply(db_session: AsyncSession, test_user: dict):
    held = await limits(db_session, test_user["id"])

    assert (held.max_live, held.max_per_user, held.idle_minutes, held.retain_days) == (
        DEFAULT_MAX_LIVE,
        DEFAULT_MAX_PER_USER,
        DEFAULT_IDLE_MINUTES,
        DEFAULT_RETAIN_DAYS,
    )
    assert (held.memory_mib, held.cpu_millicores, held.pids_limit) == (None, None, None)


async def test_the_platform_row_sets_every_limit(db_session: AsyncSession, test_user: dict):
    await _platform(
        db_session,
        max_live=20,
        max_per_user=3,
        idle_minutes=45,
        retain_days=30,
        memory_mib=1024,
        cpu_millicores=500,
        pids_limit=64,
    )

    held = await limits(db_session, test_user["id"])

    assert held.max_live == 20
    assert held.max_per_user == 3
    assert held.idle_minutes == 45
    assert held.retain_days == 30
    assert (held.memory_mib, held.cpu_millicores, held.pids_limit) == (1024, 500, 64)


async def test_a_user_row_overrides_only_what_it_sets(db_session: AsyncSession, test_user: dict):
    await _platform(db_session, max_live=20, max_per_user=3, memory_mib=1024, cpu_millicores=500)
    await _user_row(db_session, test_user["id"], max_per_user=9, memory_mib=4096)

    held = await limits(db_session, test_user["id"])

    assert held.max_per_user == 9
    assert held.memory_mib == 4096
    assert held.cpu_millicores == 500
    assert held.max_live == 20


async def test_one_users_row_never_reaches_another_user(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    await _platform(db_session, max_per_user=3)
    await _user_row(db_session, test_user["id"], max_per_user=50)

    mine = await limits(db_session, test_user["id"])
    theirs = await limits(db_session, test_user_2["id"])
    nobody = await limits(db_session)

    assert (mine.max_per_user, theirs.max_per_user, nobody.max_per_user) == (50, 3, 3)


async def test_a_limit_of_zero_is_kept_and_means_none_may_start(db_session: AsyncSession, test_user: dict):
    await _platform(db_session, max_per_user=5, max_live=4)
    await _user_row(db_session, test_user["id"], max_per_user=0)

    held = await limits(db_session, test_user["id"])

    assert held.max_per_user == 0
    assert held.max_live == 4


async def test_a_change_is_seen_by_the_next_read(db_session: AsyncSession, test_user: dict):
    row = await _platform(db_session, max_live=2)
    assert (await limits(db_session, test_user["id"])).max_live == 2

    row.max_live = 11
    await db_session.commit()

    assert (await limits(db_session, test_user["id"])).max_live == 11


async def test_there_can_be_only_one_platform_row(db_session: AsyncSession):
    await _platform(db_session, max_live=1)

    with pytest.raises(IntegrityError):
        await _platform(db_session, max_live=2)
    await db_session.rollback()

    assert len((await db_session.scalars(select(SandboxQuota).where(SandboxQuota.scope == "platform"))).all()) == 1


async def test_a_user_has_one_row_and_two_users_have_one_each(db_session: AsyncSession, test_user: dict, test_user_2: dict):
    await _user_row(db_session, test_user["id"], max_per_user=1)
    await _user_row(db_session, test_user_2["id"], max_per_user=2)

    with pytest.raises(IntegrityError):
        await _user_row(db_session, test_user["id"], max_per_user=3)
    await db_session.rollback()


@pytest.mark.parametrize(
    "values",
    [
        {"scope": "platform", "user_id": 1},
        {"scope": "user"},
        {"scope": "somebody"},
        {"scope": "platform", "memory_mib": 0},
        {"scope": "platform", "memory_mib": -5},
        {"scope": "platform", "cpu_millicores": 0},
        {"scope": "platform", "pids_limit": 0},
        {"scope": "platform", "idle_minutes": 0},
        {"scope": "platform", "retain_days": 0},
        {"scope": "platform", "max_live": -1},
        {"scope": "platform", "max_per_user": -1},
    ],
)
async def test_a_malformed_row_is_refused_by_the_database(db_session: AsyncSession, test_user: dict, values):
    if values.get("user_id") == 1:
        values = {**values, "user_id": test_user["id"]}
    row = SandboxQuota(**values)
    db_session.add(row)

    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.parametrize("column", ["max_live", "idle_minutes", "retain_days", "planning_memory_mib", "reserve_percent"])
async def test_a_user_row_cannot_carry_the_platform_only_limits(db_session: AsyncSession, test_user: dict, column):
    with pytest.raises(IntegrityError):
        await _user_row(db_session, test_user["id"], **{column: 5})
    await db_session.rollback()


async def test_deleting_a_user_removes_their_row_and_leaves_the_platform_row(db_session: AsyncSession, test_user_2: dict):
    await _platform(db_session, max_live=6)
    await _user_row(db_session, test_user_2["id"], max_per_user=9)

    await db_session.execute(text("DELETE FROM user_account WHERE id = :id"), {"id": test_user_2["id"]})
    await db_session.commit()

    rows = (await db_session.scalars(select(SandboxQuota))).all()
    assert [row.scope for row in rows] == ["platform"]


@pytest.mark.parametrize(
    ("requested", "ceiling", "default", "expected"),
    [
        (None, None, 2048, 2048),
        (None, 1000, 2048, 1000),
        (512, None, 2048, 512),
        (512, 1000, 2048, 512),
        (4096, 1000, 2048, 1000),
        (1000, 1000, 2048, 1000),
        (1, 1, 1, 1),
    ],
)
async def test_one_sandbox_gets_the_profiles_ask_held_to_the_ceiling(requested, ceiling, default, expected):
    assert effective(requested, ceiling, default) == expected
    assert effective(requested, ceiling, default, host=128) == min(expected, 128)


@pytest.mark.parametrize(
    ("host", "max_live", "reserve_percent", "expected"),
    [
        (RunnerInfo(16_000, 4096, None, 0), 20, 25, 4),
        (RunnerInfo(2_000, 16_384, None, 0), 20, 25, 2),
        (RunnerInfo(16_000, 16_384, None, 0), 3, 25, 3),
        (RunnerInfo(16_000, 16_384, 2048, 2), 20, 25, 2),
        (RunnerInfo(16_000, 4096, 2560, 2), 20, 25, 4),
        (RunnerInfo(16_000, 4096, 512, 0), 20, 0, 0),
        (RunnerInfo(16_000, 4096, None, 0), 20, 0, 5),
        (RunnerInfo(16_000, 4096, None, 0), 0, 0, 0),
    ],
)
async def test_capacity_uses_the_smallest_limit_and_accounts_for_memory_pressure(
    db_session: AsyncSession, host: RunnerInfo, max_live: int, reserve_percent: int, expected: int
):
    await _platform(db_session, max_live=max_live, planning_memory_mib=768, reserve_percent=reserve_percent)
    held = await limits(db_session)

    assert capacity(host, held).total == expected
