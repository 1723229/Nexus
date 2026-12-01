"""The schedule service and what it shows, on the real test-stack PostgreSQL."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.modules.common.exceptions import PermissionDeniedError, ResourceExistsError, ResourceNotFoundError, ValidationError
from src.modules.schedule.execution import MANUAL_PREFIX, execute
from src.modules.schedule.models import ScheduleExecution, ScheduleJob
from src.modules.schedule.presentation import native_schedule, summaries
from src.modules.schedule.schemas import ScheduleCreate
from src.modules.schedule.service import ScheduleService

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


def _values(workspace, **fields) -> ScheduleCreate:
    base = {"project_id": workspace.project_id, "name": "daily", "cron": "0 9 * * *", "prompt": "Hello"}
    return ScheduleCreate(**(base | fields))


async def _count(session_factory, job_id: int) -> int:
    async with session_factory() as db:
        return int(await db.scalar(select(func.count()).select_from(ScheduleJob).where(ScheduleJob.id == job_id)) or 0)


async def test_a_repeated_client_request_gives_back_the_first_job(session_factory, workspace):
    service = ScheduleService()
    async with session_factory() as db:
        first = await service.create(_values(workspace), workspace.user_id, db, client_request_id="req-1")
    async with session_factory() as db:
        second = await service.create(_values(workspace, name="other"), workspace.user_id, db, client_request_id="req-1")
        total = await service.count_for_user(workspace.user_id, db)

    assert second.id == first.id and second.name == "daily"
    assert total == 1


@pytest.mark.parametrize(
    ("cron", "timezone"),
    [("0 0 31 2 *", "UTC"), ("not a cron", "UTC"), ("0 9 * * *", "Mars/Olympus"), ("*/30 * * * * *", "UTC")],
)
async def test_a_schedule_that_cannot_fire_or_fires_too_often_is_refused(session_factory, workspace, cron, timezone):
    async with session_factory() as db:
        with pytest.raises(ValidationError):
            await ScheduleService().create(_values(workspace, cron=cron, timezone=timezone), workspace.user_id, db)


async def test_only_those_who_manage_the_project_make_or_run_schedules(session_factory, workspace, make_job):
    service = ScheduleService()
    job_id = await make_job()
    async with session_factory() as db:
        with pytest.raises(PermissionDeniedError):
            await service.create(_values(workspace), workspace.viewer_id, db)
    async with session_factory() as db:
        assert (await service.get(job_id, workspace.viewer_id, db)).id == job_id  # a viewer may look
        with pytest.raises(PermissionDeniedError):
            await service.start_manual(job_id, workspace.viewer_id, db)
        with pytest.raises(PermissionDeniedError):
            await service.update(job_id, {"name": "x"}, workspace.viewer_id, db)
        with pytest.raises(PermissionDeniedError):
            await service.delete(job_id, workspace.viewer_id, db)


async def test_a_stranger_does_not_find_the_schedule(session_factory, workspace, make_job):
    job_id = await make_job()
    async with session_factory() as db:
        with pytest.raises(ResourceNotFoundError):
            await ScheduleService().get(job_id, workspace.viewer_id + 10_000_000, db)


async def test_an_edit_made_from_an_old_copy_is_refused(session_factory, workspace):
    service = ScheduleService()
    async with session_factory() as db:
        job = await service.create(_values(workspace), workspace.user_id, db)
    opened = job.config_revision

    async with session_factory() as db:
        changed = await service.update(job.id, {"prompt": "New prompt"}, workspace.user_id, db, expected_revision=opened)
    assert changed.config_revision == opened + 1

    async with session_factory() as db:
        with pytest.raises(ResourceExistsError):
            await service.update(job.id, {"name": "Stale"}, workspace.user_id, db, expected_revision=opened)
    async with session_factory() as db:
        assert (await service.get(job.id, workspace.user_id, db)).name == "daily"


async def test_turning_it_off_and_on_is_not_a_new_revision(session_factory, workspace):
    service = ScheduleService()
    async with session_factory() as db:
        job = await service.create(_values(workspace), workspace.user_id, db)
    async with session_factory() as db:
        off = await service.update(job.id, {"enabled": False}, workspace.user_id, db)
    async with session_factory() as db:
        on = await service.update(job.id, {"enabled": True}, workspace.user_id, db)

    assert (off.enabled, on.enabled) == (False, True)
    assert on.config_revision == job.config_revision


async def test_turning_it_off_skips_what_waits_and_turning_it_on_clears_the_reason(
    session_factory, workspace, make_job, add_execution
):
    service = ScheduleService()
    job_id = await make_job(enabled=False, disabled_reason="too_many_failures", disabled_detail="it failed")
    waiting = await add_execution(job_id, "t1", "queued")

    async with session_factory() as db:
        job = await service.update(job_id, {"enabled": True}, workspace.user_id, db)
    assert (job.enabled, job.disabled_reason, job.disabled_detail) == (True, None, None)
    assert job.last_triggered_at is not None  # it does not make up the fires it was off for

    async with session_factory() as db:
        await service.update(job_id, {"enabled": False}, workspace.user_id, db)
    async with session_factory() as db:
        row = await db.get(ScheduleExecution, waiting)
    assert row is not None and (row.status, row.error_code) == ("skipped", "job_stopped")


async def test_a_new_cadence_starts_from_now(session_factory, workspace, make_job):
    job_id = await make_job()
    before = datetime.now(UTC)

    async with session_factory() as db:
        job = await ScheduleService().update(job_id, {"cron": "30 18 * * *"}, workspace.user_id, db)

    assert job.cron == "30 18 * * *"
    assert job.last_triggered_at is not None and job.last_triggered_at >= before


async def test_a_manual_run_is_queued_with_a_tick_that_cannot_meet_a_polled_one(session_factory, workspace, make_job):
    service = ScheduleService()
    job_id = await make_job(enabled=False)

    async with session_factory() as db:
        first = await service.start_manual(job_id, workspace.user_id, db)
    async with session_factory() as db:
        second = await service.start_manual(job_id, workspace.user_id, db)

    assert first != second and first.startswith(MANUAL_PREFIX)
    async with session_factory() as db:
        rows = list(await db.scalars(select(ScheduleExecution).where(ScheduleExecution.job_id == job_id)))
    assert sorted((row.tick, row.status) for row in rows) == sorted([(first, "queued"), (second, "queued")])


async def test_an_account_may_not_have_more_schedules_than_the_limit(session_factory, workspace, make_job):
    service = ScheduleService()
    for index in range(100):
        await make_job(name=f"filler-{index}")
    async with session_factory() as db:
        with pytest.raises(ValidationError):
            await service.create(_values(workspace), workspace.user_id, db)


async def test_deleting_removes_the_schedule_and_its_history(session_factory, workspace, make_job, add_execution):
    job_id = await make_job()
    await add_execution(job_id, "t1", "succeeded")

    async with session_factory() as db:
        await ScheduleService().delete(job_id, workspace.user_id, db)

    assert await _count(session_factory, job_id) == 0
    async with session_factory() as db:
        left = await db.scalar(select(func.count()).select_from(ScheduleExecution).where(ScheduleExecution.job_id == job_id))
    assert left == 0


async def test_the_counts_the_last_run_and_the_runs_in_flight_come_from_the_executions(
    session_factory, workspace, make_job, add_execution
):
    job_id = await make_job(cron="30 18 * * 1,3", name="Shown", agent_id=None)
    await add_execution(job_id, "a", "succeeded", created_at=T0, started_at=T0)
    await add_execution(job_id, "b", "failed", created_at=T0 + timedelta(minutes=1), error_code="x", error_message="it broke")
    await add_execution(job_id, "c", "skipped", created_at=T0 + timedelta(minutes=2), error_code="overlap")
    await add_execution(job_id, "d", "queued", created_at=T0 + timedelta(minutes=3))

    async def hand_over(turn_id: int) -> None:
        return None

    turn_id = await execute(session_factory, job_id, "d", dispatch=hand_over)
    assert turn_id is not None

    async with session_factory() as db:
        counted = (await summaries(db, [job_id]))[job_id]
        job = await db.get(ScheduleJob, job_id)
        assert job is not None
        shown = native_schedule(job, counted, now=T0)

    assert (shown["runCount"], shown["failureCount"]) == (3, 1)  # the skipped one is not a run
    assert shown["lastRun"]["status"] == "started"  # the newest one is the one that is going
    assert len(shown["inFlight"]) == 1
    assert shown["cadence"] == {"frequency": "weekly", "hour": 18, "minute": 30, "daysOfWeek": [1, 3]}
    assert shown["nextRunAt"] == "2026-01-05T18:30:00+00:00"
    assert shown["configRevision"] == 0 and shown["overlapPolicy"] == "skip"
    assert shown["lastRun"]["conversationId"] == shown["inFlight"][0]["conversationId"]


async def test_a_stopped_schedule_says_why(session_factory, make_job):
    job_id = await make_job(enabled=False, disabled_reason="invalid_schedule", disabled_detail="The cron is broken")
    async with session_factory() as db:
        job = await db.get(ScheduleJob, job_id)
        assert job is not None
        shown = native_schedule(job, (await summaries(db, [job_id]))[job_id], now=T0)

    assert shown["enabled"] is False
    assert (shown["disabledReason"], shown["disabledDetail"]) == ("invalid_schedule", "The cron is broken")
    assert "nextRunAt" not in shown and "lastRun" not in shown
