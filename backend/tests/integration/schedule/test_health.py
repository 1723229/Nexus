"""The rules that stop a schedule that keeps failing, on the real test-stack PostgreSQL."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from src.modules.schedule.health import SOURCE_CONSECUTIVE, SOURCE_PERMANENT, TOO_MANY_FAILURES, maybe_disable_unhealthy
from src.modules.schedule.models import ScheduleDisableEvent, ScheduleExecution, ScheduleJob

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
PERMANENT = "acp_auth_required"
TRANSIENT = "acp_timeout"


async def _check(session_factory, job_id: int, now: datetime) -> bool:
    async with session_factory() as db:
        stopped = await maybe_disable_unhealthy(db, job_id, now=now)
        await db.commit()
        return stopped


async def _state(session_factory, job_id: int) -> tuple[ScheduleJob, list[ScheduleDisableEvent]]:
    async with session_factory() as db:
        job = await db.get(ScheduleJob, job_id)
        events = list(await db.scalars(select(ScheduleDisableEvent).where(ScheduleDisableEvent.job_id == job_id)))
    assert job is not None
    return job, events


async def _failures(add_execution, job_id: int, code: str, count: int, *, first: datetime, prefix: str) -> None:
    for index in range(count):
        when = first + timedelta(minutes=index)
        await add_execution(job_id, f"{prefix}-{index}", "failed", created_at=when, error_code=code, finished_at=when)


async def test_failures_that_a_retry_cannot_change_stop_the_job(session_factory, make_job, add_execution):
    job_id = await make_job()
    await _failures(add_execution, job_id, PERMANENT, 3, first=T0, prefix="a")

    stopped = await _check(session_factory, job_id, T0 + timedelta(hours=1))

    job, events = await _state(session_factory, job_id)
    assert stopped is True
    assert (job.enabled, job.disabled_reason) == (False, TOO_MANY_FAILURES)
    assert [(event.reason, event.source) for event in events] == [(TOO_MANY_FAILURES, SOURCE_PERMANENT)]


async def test_fewer_failures_than_the_threshold_leave_it_running(session_factory, make_job, add_execution):
    job_id = await make_job()
    await _failures(add_execution, job_id, PERMANENT, 2, first=T0, prefix="a")

    assert await _check(session_factory, job_id, T0 + timedelta(hours=1)) is False
    assert (await _state(session_factory, job_id))[0].enabled is True


async def test_cancelled_and_skipped_runs_are_neither_failures_nor_successes(session_factory, make_job, add_execution):
    job_id = await make_job()
    await _failures(add_execution, job_id, PERMANENT, 1, first=T0, prefix="a")
    await add_execution(job_id, "c", "cancelled", created_at=T0 + timedelta(minutes=2))
    await add_execution(job_id, "s", "skipped", created_at=T0 + timedelta(minutes=3), error_code="overlap")
    await _failures(add_execution, job_id, PERMANENT, 2, first=T0 + timedelta(minutes=4), prefix="b")

    assert await _check(session_factory, job_id, T0 + timedelta(hours=1)) is True


async def test_a_success_between_failures_breaks_the_run_of_them(session_factory, make_job, add_execution):
    job_id = await make_job()
    await _failures(add_execution, job_id, PERMANENT, 2, first=T0, prefix="a")
    await add_execution(job_id, "ok", "succeeded", created_at=T0 + timedelta(minutes=2), finished_at=T0)
    await _failures(add_execution, job_id, PERMANENT, 2, first=T0 + timedelta(minutes=3), prefix="b")

    assert await _check(session_factory, job_id, T0 + timedelta(hours=1)) is False


async def test_a_long_run_of_other_failures_stops_the_job_when_nothing_succeeded_lately(
    session_factory, make_job, add_execution
):
    job_id = await make_job()
    await _failures(add_execution, job_id, TRANSIENT, 4, first=T0, prefix="a")
    assert await _check(session_factory, job_id, T0 + timedelta(hours=1)) is False  # four is not yet five
    await _failures(add_execution, job_id, TRANSIENT, 1, first=T0 + timedelta(minutes=10), prefix="b")

    stopped = await _check(session_factory, job_id, T0 + timedelta(hours=1))

    job, events = await _state(session_factory, job_id)
    assert stopped is True
    assert [(event.reason, event.source) for event in events] == [(TOO_MANY_FAILURES, SOURCE_CONSECUTIVE)]
    assert job.enabled is False


async def test_a_recent_success_keeps_a_job_that_failed_through_an_outage(session_factory, make_job, add_execution):
    job_id = await make_job()
    await add_execution(job_id, "ok", "succeeded", created_at=T0 - timedelta(hours=3), finished_at=T0 - timedelta(hours=3))
    await _failures(add_execution, job_id, TRANSIENT, 5, first=T0, prefix="a")

    assert await _check(session_factory, job_id, T0 + timedelta(hours=1)) is False


async def test_a_success_outside_the_window_does_not_keep_it(session_factory, make_job, add_execution):
    job_id = await make_job()
    old = T0 - timedelta(days=3)
    await add_execution(job_id, "ok", "succeeded", created_at=old, finished_at=old)
    await _failures(add_execution, job_id, TRANSIENT, 5, first=T0, prefix="a")

    assert await _check(session_factory, job_id, T0 + timedelta(hours=1)) is True


async def test_after_it_is_turned_back_on_only_later_failures_count(session_factory, make_job, add_execution):
    job_id = await make_job()
    await _failures(add_execution, job_id, PERMANENT, 3, first=T0, prefix="a")
    stopped_at = T0 + timedelta(hours=1)
    assert await _check(session_factory, job_id, stopped_at) is True

    async with session_factory() as db:  # the owner turns it back on
        job = await db.get(ScheduleJob, job_id)
        assert job is not None
        job.enabled, job.disabled_reason = True, None
        await db.commit()

    await _failures(add_execution, job_id, PERMANENT, 2, first=stopped_at + timedelta(minutes=5), prefix="b")
    assert await _check(session_factory, job_id, stopped_at + timedelta(hours=1)) is False  # the old three are not counted

    await _failures(add_execution, job_id, PERMANENT, 1, first=stopped_at + timedelta(minutes=30), prefix="c")
    assert await _check(session_factory, job_id, stopped_at + timedelta(hours=2)) is True
    assert len((await _state(session_factory, job_id))[1]) == 2


async def test_stopping_a_job_skips_the_executions_waiting_for_it(session_factory, make_job, add_execution):
    job_id = await make_job()
    await _failures(add_execution, job_id, PERMANENT, 3, first=T0, prefix="a")
    waiting = await add_execution(job_id, "waiting", "queued", created_at=T0 + timedelta(minutes=10))

    await _check(session_factory, job_id, T0 + timedelta(hours=1))

    async with session_factory() as db:
        row = await db.get(ScheduleExecution, waiting)
    assert row is not None
    assert (row.status, row.error_code) == ("skipped", "job_stopped")
