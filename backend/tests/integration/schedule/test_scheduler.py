"""Polling on the real test-stack PostgreSQL, at instants the tests choose."""

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select

from src.modules.schedule.models import ScheduleDisableEvent, ScheduleExecution, ScheduleJob
from src.modules.schedule.scheduler import poll_and_schedule, stalled

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)  # a Monday, 09:00 UTC; the same instant the fixtures default to


async def _executions(session_factory, job_id: int) -> list[ScheduleExecution]:
    async with session_factory() as db:
        rows = await db.scalars(
            select(ScheduleExecution).where(ScheduleExecution.job_id == job_id).order_by(ScheduleExecution.id)
        )
        return list(rows)


async def _job(session_factory, job_id: int) -> ScheduleJob:
    async with session_factory() as db:
        job = await db.get(ScheduleJob, job_id)
        assert job is not None
        return job


async def test_a_job_fires_once_when_its_time_has_passed(session_factory, make_job):
    job_id = await make_job(created_at=T0 - timedelta(minutes=1))

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(seconds=30))
    again = await poll_and_schedule(session_factory, now=T0 + timedelta(minutes=2))

    assert [fire.tick for fire in fires if fire.job_id == job_id] == [T0.isoformat()]
    assert [fire for fire in again if fire.job_id == job_id] == []
    assert [row.status for row in await _executions(session_factory, job_id)] == ["queued"]
    assert (await _job(session_factory, job_id)).last_triggered_at == T0


async def test_a_new_job_does_not_make_up_the_past(session_factory, make_job):
    job_id = await make_job(created_at=T0 + timedelta(hours=1))  # created after today's 09:00

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(hours=1, minutes=5))

    assert [fire for fire in fires if fire.job_id == job_id] == []
    assert await _executions(session_factory, job_id) == []


async def test_a_scheduler_that_was_down_fires_what_it_missed_once(session_factory, make_job):
    job_id = await make_job(cron="*/5 * * * *", last_triggered_at=T0)

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(hours=2, minutes=3))

    assert [fire.tick for fire in fires if fire.job_id == job_id] == [(T0 + timedelta(hours=2)).isoformat()]
    assert len(await _executions(session_factory, job_id)) == 1


async def test_the_timezone_decides_when_it_is_due(session_factory, make_job):
    # 09:00 in Asia/Tokyo is 00:00 UTC.
    midnight = T0 - timedelta(hours=9)
    job_id = await make_job(timezone="Asia/Tokyo", created_at=midnight - timedelta(days=1))

    before = await poll_and_schedule(session_factory, now=midnight - timedelta(minutes=30))
    after = await poll_and_schedule(session_factory, now=midnight + timedelta(minutes=1))

    assert [fire for fire in before if fire.job_id == job_id] == []
    assert [fire.tick for fire in after if fire.job_id == job_id] == [midnight.isoformat()]


async def test_an_expression_that_cannot_be_evaluated_stops_the_job(session_factory, make_job, add_execution):
    job_id = await make_job(cron="not a cron", created_at=T0 - timedelta(days=1))
    waiting = await add_execution(job_id, "old-tick", "queued")

    fires = await poll_and_schedule(session_factory, now=T0)

    assert [fire for fire in fires if fire.job_id == job_id] == []
    job = await _job(session_factory, job_id)
    assert job.enabled is False
    assert job.disabled_reason == "invalid_schedule"
    async with session_factory() as db:
        events = list(await db.scalars(select(ScheduleDisableEvent).where(ScheduleDisableEvent.job_id == job_id)))
        skipped = await db.get(ScheduleExecution, waiting)
    assert [(event.reason, event.source) for event in events] == [("invalid_schedule", "invalid_schedule")]
    assert skipped is not None
    assert (skipped.status, skipped.error_code) == ("skipped", "job_stopped")


async def test_schedulers_polling_together_fire_every_job_once(session_factory, make_job):
    ids = [await make_job(created_at=T0 - timedelta(minutes=5), name=f"job-{index}") for index in range(12)]

    results = await asyncio.gather(*(poll_and_schedule(session_factory, now=T0 + timedelta(seconds=5)) for _ in range(4)))

    fired = [fire.job_id for result in results for fire in result if fire.job_id in ids]
    assert sorted(fired) == sorted(ids)
    async with session_factory() as db:
        total = await db.scalar(select(func.count()).select_from(ScheduleExecution).where(ScheduleExecution.job_id.in_(ids)))
    assert total == len(ids)


async def test_a_large_table_is_walked_fairly_in_batches(session_factory, make_job):
    ids = [await make_job(created_at=T0 - timedelta(minutes=5), name=f"walk-{index}") for index in range(5)]
    now = T0 + timedelta(seconds=5)
    batches = []
    for _ in range(3):
        fires = await poll_and_schedule(session_factory, batch_size=2, now=now)
        batches.append({fire.job_id for fire in fires if fire.job_id in ids})

    # Each poll takes the jobs nobody has read lately, so none is read again before the others were.
    assert [len(batch) for batch in batches] == [2, 2, 1]
    assert set().union(*batches) == set(ids)


async def test_a_fire_while_the_last_run_is_going_is_skipped_by_default(session_factory, make_job, add_execution):
    job_id = await make_job(created_at=T0 - timedelta(minutes=5))
    await add_execution(job_id, "earlier", "running")

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(seconds=5))

    assert [fire for fire in fires if fire.job_id == job_id] == []
    rows = await _executions(session_factory, job_id)
    assert [(row.tick, row.status, row.error_code) for row in rows] == [
        ("earlier", "running", None),
        (T0.isoformat(), "skipped", "overlap"),
    ]


async def test_a_job_that_allows_overlap_runs_beside_the_last_run(session_factory, make_job, add_execution):
    job_id = await make_job(created_at=T0 - timedelta(minutes=5), overlap_policy="allow")
    await add_execution(job_id, "earlier", "running")

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(seconds=5))

    assert [fire.tick for fire in fires if fire.job_id == job_id] == [T0.isoformat()]


async def test_a_fire_that_is_already_recorded_is_not_recorded_again(session_factory, make_job, add_execution):
    job_id = await make_job(created_at=T0 - timedelta(minutes=5))
    await add_execution(job_id, T0.isoformat(), "queued")

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(seconds=5))

    assert [fire for fire in fires if fire.job_id == job_id] == []
    assert len(await _executions(session_factory, job_id)) == 1
    assert (await _job(session_factory, job_id)).last_triggered_at == T0


async def test_a_disabled_job_is_not_polled(session_factory, make_job):
    job_id = await make_job(created_at=T0 - timedelta(minutes=5), enabled=False)

    fires = await poll_and_schedule(session_factory, now=T0 + timedelta(seconds=5))

    assert [fire for fire in fires if fire.job_id == job_id] == []


async def test_stalled_executions_are_sent_again_and_lost_ones_fail(session_factory, make_job, add_execution):
    job_id = await make_job()
    now = T0 + timedelta(hours=1)
    await add_execution(job_id, "fresh", "queued", created_at=now - timedelta(seconds=10))
    await add_execution(job_id, "unsent", "queued", created_at=now - timedelta(minutes=5))
    lost = await add_execution(job_id, "lost", "running", started_at=now - timedelta(minutes=30))
    await add_execution(job_id, "started", "running", started_at=now - timedelta(minutes=1))

    again = await stalled(session_factory, now=now)

    assert [pair for pair in again if pair[0] == job_id] == [(job_id, "unsent")]
    async with session_factory() as db:
        row = await db.get(ScheduleExecution, lost)
    assert row is not None
    assert (row.status, row.error_code) == ("failed", "lost")
