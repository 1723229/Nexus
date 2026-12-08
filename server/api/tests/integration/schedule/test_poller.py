"""The poller on a real Postgres, with a clock the test holds."""

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.infrastructure.database.session import build_engine
from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver
from src.modules.conversation.models import Conversation
from src.modules.conversation.reconciler import reconcile
from src.modules.project.models import Project, ProjectMember
from src.modules.sandbox.models import SandboxInstance
from src.modules.schedule import launcher as scheduled_launcher
from src.modules.schedule.exceptions import ScheduleLimitReachedError
from src.modules.schedule.models import ExecutionStatus, ScheduleDisableEvent, ScheduleExecution, ScheduleJob
from src.modules.schedule.poller import (
    FAILURES_TO_DISABLE,
    REASON_EXHAUSTED,
    REASON_FAILING,
    REASON_INVALID,
    REASON_OWNER_LEFT,
    TransientLaunchError,
    _run_one,
    give_up_on_lost_runs,
    poll,
    settle,
    start_queued,
)
from src.modules.schedule.schemas import ScheduleCreate, ScheduleUpdate
from src.modules.schedule.service import MAX_JOBS_PER_USER, ScheduleService
from src.modules.user.models import User
from tests.model_routing import seed_selection


def at(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


CREATED = at(2026, 12, 1)
NOON = at(2026, 12, 3, 12, 5)


async def _job(db: AsyncSession, owner: int, **change) -> ScheduleJob:
    job = ScheduleJob(
        owner_id=owner,
        name=change.pop("name", f"job-{uuid.uuid4().hex[:6]}"),
        cron=change.pop("cron", "0 * * * *"),
        prompt="do the thing",
        **change,
    )
    db.add(job)
    await db.commit()
    await db.execute(update(ScheduleJob).where(ScheduleJob.id == job.id).values(created_at=CREATED))
    await db.commit()
    await db.refresh(job)

    return job


async def _executions(db: AsyncSession, job_id: int) -> list[ScheduleExecution]:
    found = await db.execute(
        select(ScheduleExecution)
        .where(ScheduleExecution.job_id == job_id)
        .order_by(ScheduleExecution.id)
        .execution_options(populate_existing=True)
    )

    return list(found.scalars().all())


async def _fresh(db: AsyncSession, job: ScheduleJob) -> ScheduleJob:
    await db.refresh(job)

    return job


async def test_a_due_job_gets_one_queued_run_named_by_its_tick(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])

    report = await poll(db_session, now=NOON)
    runs = await _executions(db_session, job.id)

    assert report.queued == [job.id]
    assert [(run.tick, run.status) for run in runs] == [("2026-12-03T12:00:00+00:00", "queued")]
    assert (await _fresh(db_session, job)).last_triggered_at == at(2026, 12, 3, 12)


@pytest.mark.parametrize("delay_minutes", [0, 3, 120])
async def test_the_last_finite_occurrence_is_queued_once_and_can_still_dispatch(db_session, test_user, delay_minutes):
    last = at(2026, 12, 31, 9)
    job = await _job(db_session, test_user["id"], cron="0 9 31 12 * 0 2026", next_run_at=last)
    identifier = job.id
    now = last + timedelta(minutes=delay_minutes)

    report = await poll(db_session, now=now)
    assert report.queued == report.disabled == [identifier]
    assert (await poll(db_session, now=now + timedelta(minutes=1))).queued == []
    assert (await _fresh(db_session, job)).disabled_reason == REASON_EXHAUSTED
    [run] = await _executions(db_session, identifier)
    assert run.status == "queued" and run.tick == last.isoformat()
    launch = _Launcher()
    assert await start_queued(db_session, now=now, launch=launch) == 1
    assert (await _executions(db_session, identifier))[0].conversation_id is not None


async def test_polling_again_in_the_same_tick_adds_nothing(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])

    await poll(db_session, now=NOON)
    again = await poll(db_session, now=NOON + timedelta(minutes=10))

    assert again.queued == []
    assert len(await _executions(db_session, job.id)) == 1


async def test_a_repeated_delivery_of_the_same_tick_lands_one_row(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    await db_session.execute(
        update(ScheduleJob).where(ScheduleJob.id == job.id).values(last_triggered_at=None, next_run_at=None)
    )
    await db_session.commit()

    await poll(db_session, now=NOON + timedelta(minutes=1))

    assert len(await _executions(db_session, job.id)) == 1


async def test_a_job_made_after_the_latest_tick_does_not_run_for_it(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await db_session.execute(update(ScheduleJob).where(ScheduleJob.id == job.id).values(created_at=at(2026, 12, 3, 12, 2)))
    await db_session.commit()

    report = await poll(db_session, now=NOON)

    assert report.queued == []
    assert await _executions(db_session, job.id) == []


async def test_after_downtime_only_the_latest_tick_runs_once(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await db_session.execute(
        update(ScheduleJob).where(ScheduleJob.id == job.id).values(last_triggered_at=NOON - timedelta(days=3))
    )
    await db_session.commit()

    await poll(db_session, now=NOON)

    assert [run.tick for run in await _executions(db_session, job.id)] == ["2026-12-03T12:00:00+00:00"]


async def test_a_disabled_or_deleted_job_is_not_polled(db_session: AsyncSession, test_user: dict) -> None:
    off = await _job(db_session, test_user["id"], enabled=False)
    gone = await _job(db_session, test_user["id"])
    await db_session.execute(update(ScheduleJob).where(ScheduleJob.id == gone.id).values(is_deleted=True))
    await db_session.commit()

    report = await poll(db_session, now=NOON)

    assert report.looked_at == 0
    assert await _executions(db_session, off.id) == [] and await _executions(db_session, gone.id) == []


async def test_an_invalid_expression_switches_the_job_off_and_says_why(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"], cron="not cron")

    report = await poll(db_session, now=NOON)
    job = await _fresh(db_session, job)
    events = (
        (await db_session.execute(select(ScheduleDisableEvent).where(ScheduleDisableEvent.job_id == job.id))).scalars().all()
    )

    assert report.disabled == [job.id]
    assert job.enabled is False and job.disabled_reason == REASON_INVALID and job.disabled_at == NOON
    assert [(event.reason, event.source) for event in events] == [(REASON_INVALID, "system")]
    assert await _executions(db_session, job.id) == []


async def test_a_bad_job_does_not_stop_the_good_ones(db_session: AsyncSession, test_user: dict) -> None:
    bad = await _job(db_session, test_user["id"], cron="not cron")
    good = await _job(db_session, test_user["id"])

    report = await poll(db_session, now=NOON)

    assert report.disabled == [bad.id] and report.queued == [good.id]


async def test_a_job_whose_last_run_is_still_going_skips_the_next_tick(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)

    report = await poll(db_session, now=NOON + timedelta(hours=1))
    runs = await _executions(db_session, job.id)

    assert report.skipped == 1 and report.queued == []
    assert [run.status for run in runs] == ["queued", "skipped"]


async def test_a_job_that_allows_overlap_queues_the_next_tick_anyway(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"], overlap_policy="allow")
    await poll(db_session, now=NOON)

    report = await poll(db_session, now=NOON + timedelta(hours=1))

    assert report.queued == [job.id]
    assert [run.status for run in await _executions(db_session, job.id)] == ["queued", "queued"]


async def test_a_finished_conversation_does_not_skip_the_next_tick(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    await start_queued(db_session, launch=_Launcher(), now=NOON)
    [previous] = await _executions(db_session, job.id)
    await db_session.execute(
        update(Conversation).where(Conversation.id == previous.conversation_id).values(execution_status="finished")
    )
    await db_session.commit()

    report = await poll(db_session, now=NOON + timedelta(hours=1))

    assert report.queued == [job.id] and report.skipped == 0


async def test_one_tick_is_recorded_for_every_due_job_across_batches(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    owners = (test_user["id"], test_user_2["id"])
    jobs = [ScheduleJob(owner_id=owners[i % 2], name=f"due-{i}", cron="* * * * *", prompt="test") for i in range(51)]
    for job in jobs:
        job.created_at = CREATED
    db_session.add_all(jobs)
    await db_session.commit()

    report = await poll(db_session, now=NOON)

    assert set(report.queued) == {job.id for job in jobs}
    executions = (await db_session.scalars(select(ScheduleExecution))).all()
    assert len(executions) == 51
    assert {run.tick for run in executions} == {NOON.isoformat()}


async def test_after_downtime_a_stored_deadline_still_coalesces_to_the_latest_tick(
    db_session: AsyncSession, test_user: dict
) -> None:
    owner = test_user["id"]
    job = await ScheduleService().create(
        ScheduleCreate(name="coalesced", cron="* * * * *", prompt="test"), owner, db_session, now=NOON
    )
    after_downtime = NOON + timedelta(minutes=8)

    assert (await poll(db_session, now=after_downtime)).queued == [job.id]
    [run] = await _executions(db_session, job.id)
    assert run.tick == after_downtime.isoformat()
    assert (await ScheduleService().get(job.id, owner, db_session)).next_run_at == after_downtime + timedelta(minutes=1)


async def test_a_project_job_is_switched_off_when_its_owner_left_the_project(
    db_session: AsyncSession, test_user: dict, test_user_2: dict
) -> None:
    project = Project(name=f"sched-{uuid.uuid4().hex[:6]}", created_by=test_user["id"])
    db_session.add(project)
    await db_session.commit()
    db_session.add(ProjectMember(project_id=project.id, user_id=test_user["id"], role="maintainer"))
    await db_session.commit()
    stayed = await _job(db_session, test_user["id"], project_id=project.id)
    left = await _job(db_session, test_user_2["id"], project_id=project.id)

    report = await poll(db_session, now=NOON)
    left = await _fresh(db_session, left)

    assert report.queued == [stayed.id] and report.disabled == [left.id]
    assert left.disabled_reason == REASON_OWNER_LEFT and left.enabled is False


class _Launcher:
    """Stands in for the code that makes a conversation; the tests choose what each call does."""

    def __init__(self, *, fail: Exception | None = None) -> None:
        self.fail = fail
        self.seen: list[int] = []

    async def __call__(self, db: AsyncSession, job: ScheduleJob, _execution: ScheduleExecution) -> str:
        self.seen.append(job.id)
        if self.fail is not None:
            raise self.fail
        conversation = Conversation(id=str(uuid.uuid4()), owner_id=job.owner_id)
        db.add(conversation)
        await db.flush()

        return conversation.id


async def test_a_queued_run_is_launched_and_linked_to_its_conversation(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    launcher = _Launcher()

    started = await start_queued(db_session, launch=launcher, now=NOON)
    [run] = await _executions(db_session, job.id)

    assert started == 1 and launcher.seen == [job.id]
    assert run.status == "running" and run.started_at == NOON and run.conversation_id is not None


@pytest.mark.parametrize("reenable", [False, True])
async def test_pausing_cancels_queued_cron_runs_but_allows_a_manual_run(
    db_session: AsyncSession, test_user: dict, reenable: bool
) -> None:
    owner = test_user["id"]
    job = await _job(db_session, owner)
    await poll(db_session, now=NOON)
    service = ScheduleService()
    await service.change(job.id, ScheduleUpdate(enabled=False), owner, db_session, now=NOON)
    manual = await service.run_now(job.id, owner, db_session)
    if reenable:
        await service.change(job.id, ScheduleUpdate(enabled=True), owner, db_session, now=NOON)

    launcher = _Launcher()
    assert await start_queued(db_session, launch=launcher, now=NOON) == 1

    automatic, explicit = await _executions(db_session, job.id)
    assert automatic.status == "cancelled" and automatic.conversation_id is None
    assert explicit.id == manual.id and explicit.status == "running" and explicit.conversation_id


async def test_launch_rollback_does_not_interrupt_the_rest_of_the_batch(db_session: AsyncSession, test_user: dict) -> None:
    bad_id = (await _job(db_session, test_user["id"])).id
    good_id = (await _job(db_session, test_user["id"])).id
    await poll(db_session, now=NOON)

    async def launch(db: AsyncSession, job: ScheduleJob, execution: ScheduleExecution) -> str:
        if job.id == bad_id:
            # The production launcher may have opened a transaction before it fails.
            await db.execute(select(Conversation.id).limit(1))
            raise RuntimeError("Model credential unavailable")
        return await _Launcher()(db, job, execution)

    assert await start_queued(db_session, launch=launch, now=NOON) == 1
    [bad] = await _executions(db_session, bad_id)
    [good] = await _executions(db_session, good_id)
    assert bad.status == "failed" and bad.finished_at == NOON and bad.error == "Model credential unavailable"
    assert good.status == "running" and good.conversation_id is not None


async def test_a_launch_that_cannot_find_room_is_skipped_and_not_counted_against_the_job(
    db_session: AsyncSession, test_user: dict
) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)

    await start_queued(db_session, launch=_Launcher(fail=TransientLaunchError("no free sandbox")), now=NOON)
    [run] = await _executions(db_session, job.id)

    assert run.status == "skipped" and "no free sandbox" in (run.error or "")
    assert (await _fresh(db_session, job)).enabled is True


async def test_a_launch_that_fails_is_recorded_as_failed(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)

    await start_queued(db_session, launch=_Launcher(fail=RuntimeError("no key")), now=NOON)
    [run] = await _executions(db_session, job.id)

    assert run.status == "failed" and run.error == "no key"
    assert (await _fresh(db_session, job)).enabled is True


async def _fail_runs(db: AsyncSession, job: ScheduleJob, count: int, start: datetime) -> None:
    for number in range(count):
        now = start + timedelta(hours=number)
        await db.execute(update(ScheduleJob).where(ScheduleJob.id == job.id).values(last_triggered_at=None, next_run_at=None))
        await db.commit()
        await poll(db, now=now)
        await start_queued(db, launch=_Launcher(fail=RuntimeError("boom")), now=now)


async def test_consecutive_failures_switch_the_job_off_in_the_same_pass(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"], overlap_policy="allow")

    await _fail_runs(db_session, job, FAILURES_TO_DISABLE - 1, at(2026, 12, 3, 12, 5))
    assert (await _fresh(db_session, job)).enabled is True
    await _fail_runs(db_session, job, 1, at(2026, 12, 3, 20, 5))
    job = await _fresh(db_session, job)
    events = (
        (await db_session.execute(select(ScheduleDisableEvent).where(ScheduleDisableEvent.job_id == job.id))).scalars().all()
    )

    assert job.enabled is False and job.disabled_reason == REASON_FAILING
    assert [(event.reason, event.source) for event in events] == [(REASON_FAILING, "system")]
    assert events[0].execution_id is not None


async def test_a_success_between_failures_resets_the_count(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"], overlap_policy="allow")
    await _fail_runs(db_session, job, 2, at(2026, 12, 3, 12, 5))
    await db_session.execute(
        update(ScheduleJob).where(ScheduleJob.id == job.id).values(last_triggered_at=None, next_run_at=None)
    )
    await db_session.commit()
    await poll(db_session, now=at(2026, 12, 3, 15, 5))
    await start_queued(db_session, launch=_Launcher(), now=at(2026, 12, 3, 15, 5))
    await db_session.execute(update(Conversation).values(execution_status="finished"))
    await db_session.commit()
    await settle(db_session, now=at(2026, 12, 3, 15, 10))

    await _fail_runs(db_session, job, 1, at(2026, 12, 3, 18, 5))

    assert (await _fresh(db_session, job)).enabled is True


async def test_after_it_is_switched_on_again_only_later_failures_count(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"], overlap_policy="allow")
    await _fail_runs(db_session, job, FAILURES_TO_DISABLE, at(2026, 12, 3, 12, 5))
    assert (await _fresh(db_session, job)).enabled is False

    await db_session.execute(update(ScheduleJob).where(ScheduleJob.id == job.id).values(enabled=True, disabled_reason=None))
    await db_session.commit()
    await _fail_runs(db_session, job, FAILURES_TO_DISABLE - 1, at(2026, 12, 4, 12, 5))

    assert (await _fresh(db_session, job)).enabled is True


@pytest.mark.parametrize(
    ("conversation_status", "expected"),
    [
        ("finished", "succeeded"),
        ("error", "failed"),
        ("stuck", "failed"),
        ("running", "running"),
        ("waiting_for_confirmation", "running"),
        ("paused", "running"),
        ("idle", "running"),
    ],
)
async def test_a_run_closes_when_its_conversation_ends(
    db_session: AsyncSession, test_user: dict, conversation_status: str, expected: str
) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    await start_queued(db_session, launch=_Launcher(), now=NOON)
    await db_session.execute(update(Conversation).values(execution_status=conversation_status))
    await db_session.commit()

    await settle(db_session, now=NOON + timedelta(minutes=5))
    [run] = await _executions(db_session, job.id)

    assert run.status == expected
    assert (run.finished_at is not None) == (expected != "running")


async def test_a_deleted_conversation_cancels_its_run(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    await start_queued(db_session, launch=_Launcher(), now=NOON)
    await db_session.execute(update(Conversation).values(is_deleted=True))
    await db_session.commit()

    await settle(db_session, now=NOON + timedelta(minutes=5))

    assert [run.status for run in await _executions(db_session, job.id)] == ["cancelled"]


async def test_a_run_handed_out_and_lost_is_failed_after_a_while(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    await db_session.execute(
        update(ScheduleExecution).where(ScheduleExecution.job_id == job.id).values(status="running", started_at=NOON)
    )
    await db_session.commit()

    early = await give_up_on_lost_runs(db_session, now=NOON + timedelta(minutes=1), after=timedelta(minutes=10))
    late = await give_up_on_lost_runs(db_session, now=NOON + timedelta(minutes=30), after=timedelta(minutes=10))

    assert (early, late) == (0, 1)
    [run] = await _executions(db_session, job.id)
    assert run.status == "failed"
    # A delayed worker that resumes after cleanup won the claim cannot start the prompt.
    assert await _run_one(db_session, run.id, _Launcher(), NOON) == 0
    assert await db_session.scalar(select(func.count()).select_from(Conversation)) == 0


async def test_two_pollers_at_once_make_one_run_per_job_and_tick(
    db_session: AsyncSession, test_user: dict, test_db_engine
) -> None:
    job = await _job(db_session, test_user["id"])

    factory = async_sessionmaker(test_db_engine, expire_on_commit=False)

    async def one() -> int:
        async with factory() as session:
            return len((await poll(session, now=NOON)).queued)

    results = await asyncio.gather(*(one() for _ in range(6)))

    assert sum(results) == 1
    assert len(await _executions(db_session, job.id)) == 1
    assert ExecutionStatus.QUEUED.value == "queued"


async def test_inactive_owner_cannot_queue_or_launch_work(db_session: AsyncSession, test_user: dict) -> None:
    owner = test_user["id"]
    pending = await _job(db_session, owner)
    await poll(db_session, now=NOON)
    due = await _job(db_session, owner)
    await db_session.execute(update(User).where(User.id == owner).values(is_deleted=True))
    await db_session.commit()

    assert await start_queued(db_session, launch=_Launcher(), now=NOON) == 0
    [cancelled] = await _executions(db_session, pending.id)
    assert cancelled.status == "cancelled" and cancelled.finished_at == NOON
    assert cancelled.conversation_id is None
    report = await poll(db_session, now=NOON)
    assert due.id in report.disabled
    assert not await _executions(db_session, due.id)
    for job in (due, pending):
        assert not (await _fresh(db_session, job)).enabled
        assert job.disabled_reason == "owner_inactive"


async def test_lost_run_sweep_during_a_slow_launch_preserves_live_and_queued_work(
    db_session: AsyncSession, test_user: dict, test_db_engine
) -> None:
    first = await _job(db_session, test_user["id"])
    second = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    factory = async_sessionmaker(test_db_engine, expire_on_commit=False)
    swept = []
    other_started = []

    async def slow_launch(db: AsyncSession, job: ScheduleJob, execution: ScheduleExecution) -> str:
        await db.commit()  # Provisioning makes its reservation visible before it starts the container.
        async with factory() as worker:
            swept.append(await give_up_on_lost_runs(worker, now=NOON + timedelta(hours=1), after=timedelta(minutes=15)))
            other_started.append(await start_queued(worker, launch=_Launcher(), now=NOON + timedelta(hours=1)))
        return await _Launcher()(db, job, execution)

    assert await start_queued(db_session, launch=slow_launch, now=NOON) == 1
    assert swept == [0] and other_started == [1]
    for job in (first, second):
        [execution] = await _executions(db_session, job.id)
        assert execution.status == "running" and execution.conversation_id
    assert execution.started_at == NOON + timedelta(hours=1)


async def test_vanished_sandbox_closes_scheduled_run_and_releases_next_tick(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    await start_queued(db_session, launch=_Launcher(), now=NOON)
    [run] = await _executions(db_session, job.id)
    assert run.conversation_id is not None
    db_session.add(SandboxInstance(conversation_id=run.conversation_id, state="running"))
    await db_session.execute(
        update(Conversation).where(Conversation.id == run.conversation_id).values(execution_status="running")
    )
    await db_session.commit()

    report = await reconcile(db_session, driver=DockerSandboxDriver(deployment=f"schedule-{uuid.uuid4().hex}"))
    assert report is not None and report.vanished == [run.conversation_id]
    assert await settle(db_session, now=NOON) == 1
    [run] = await _executions(db_session, job.id)
    assert run.status == "failed" and run.finished_at == NOON and run.error
    assert (await poll(db_session, now=NOON + timedelta(hours=1))).queued == [job.id]


async def test_concurrent_creates_share_the_last_quota_slot(db_session: AsyncSession, test_user: dict, test_db_engine) -> None:
    owner = test_user["id"]
    db_session.add_all(
        [ScheduleJob(owner_id=owner, name=f"old-{i}", cron="0 * * * *", prompt="test") for i in range(MAX_JOBS_PER_USER - 1)]
    )
    await db_session.commit()
    factory = async_sessionmaker(test_db_engine, expire_on_commit=False)
    ready = asyncio.Barrier(4)

    async def create(i: int) -> bool:
        async with factory() as worker:
            await worker.connection()
            await ready.wait()
            try:
                await ScheduleService().create(ScheduleCreate(name=f"new-{i}", cron="0 * * * *", prompt="test"), owner, worker)
            except ScheduleLimitReachedError:
                return False
            return True

    assert sum(await asyncio.gather(*(create(i) for i in range(4)))) == 1
    assert await db_session.scalar(select(func.count()).select_from(ScheduleJob)) == MAX_JOBS_PER_USER


async def test_legacy_jobs_over_quota_remain_visible(db_session: AsyncSession, test_user: dict) -> None:
    owner = test_user["id"]
    jobs = [ScheduleJob(owner_id=owner, name=f"job-{i}", cron="0 * * * *", prompt="test") for i in range(MAX_JOBS_PER_USER + 1)]
    db_session.add_all(jobs)
    await db_session.commit()
    assert {row.id for row in await ScheduleService().list_mine(owner, db_session)} == {job.id for job in jobs}


async def test_worker_can_launch_with_one_pool_connection(db_session: AsyncSession, test_user: dict, test_db_url) -> None:
    await _job(db_session, test_user["id"])
    await poll(db_session, now=NOON)
    engine = build_engine(test_db_url, pool_size=1, max_overflow=0, pool_timeout=1)
    try:
        async with AsyncSession(engine, expire_on_commit=False) as worker:
            assert await start_queued(worker, launch=_Launcher(), now=NOON) == 1
    finally:
        await engine.dispose()


@pytest.mark.parametrize("accepted_before_disconnect", [False, True])
@pytest.mark.parametrize("delay_confirmation", [False, True])
async def test_worker_restart_resolves_dispatch_with_the_same_message_identity(
    db_session: AsyncSession,
    test_user: dict,
    test_db_engine,
    monkeypatch,
    accepted_before_disconnect: bool,
    delay_confirmation: bool,
) -> None:
    owner = test_user["id"]
    selection = await seed_selection(db_session, owner, "schedule-replay-test")
    job = await _job(db_session, owner)
    await poll(db_session, now=NOON)
    cid = str(uuid.uuid4())
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)
    creates = []
    posted: list[dict[str, Any]] = []
    saved: dict[str, Any] = {}
    linked_before_post = []

    async def provision(db, owner, payload, **kwargs):
        creates.append(cid)
        assert kwargs["scheduled"] is True
        # A retry's rollback expires both of the launcher's loaded ORM objects.
        await db.rollback()
        db.add(Conversation(id=cid, owner_id=owner, execution_snapshot=selection.snapshot()))
        await db.flush()
        db.add(SandboxInstance(conversation_id=cid, state="running", endpoint="http://sandbox.test"))
        await db.commit()
        return cid

    async def engine(request):
        if request.method == "GET":
            assert request.url.path.endswith(f"/conversations/{cid}"), "do not confuse a saved event with a started run"
            return httpx.Response(
                200, json={"execution_status": "idle" if delay_confirmation and len(posted) == 2 else "running"}
            )
        assert request.method == "POST"
        body = json.loads(request.content)
        async with sessions() as observer:
            [run] = await _executions(observer, job.id)
            linked_before_post.append(run.conversation_id)
        posted.append(body)
        message_id = body.get("client_message_id")
        if accepted_before_disconnect or len(posted) > 1:
            saved[message_id] = {"kind": "MessageEvent", "source": "user", "id": message_id}
        if len(posted) == 1:
            raise asyncio.CancelledError
        return httpx.Response(200)

    monkeypatch.setattr(scheduled_launcher, "create", provision)
    driver = DockerSandboxDriver(deployment=f"schedule-{uuid.uuid4().hex}")
    async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
        launch = scheduled_launcher.make_launcher(driver=driver, client=client)
        with pytest.raises(asyncio.CancelledError):
            await start_queued(db_session, launch=launch, now=NOON)
        await ScheduleService().change(job.id, ScheduleUpdate(prompt="Edited after dispatch"), owner, db_session)
        resumed = await start_queued(db_session, launch=launch, now=NOON + timedelta(minutes=1))
        if delay_confirmation:
            assert resumed == 0
            [pending] = await _executions(db_session, job.id)
            assert pending.dispatch_prompt == "do the thing"
            resumed = await start_queued(db_session, launch=launch, now=NOON + timedelta(minutes=2))
        assert resumed == 1

    [run] = await _executions(db_session, job.id)
    assert creates == [cid] and run.status == "running" and run.conversation_id == cid
    assert linked_before_post == [cid] * len(posted)
    assert len(posted) == 2 + int(delay_confirmation)
    assert len(saved) == 1 and uuid.UUID(posted[0]["client_message_id"])
    assert all(body == posted[0] for body in posted)
    assert posted[0]["content"][0]["text"] == "do the thing"


async def test_unconfirmed_dispatch_expires_without_losing_its_conversation(db_session: AsyncSession, test_user: dict) -> None:
    job = await _job(db_session, test_user["id"])
    conversation = Conversation(id=str(uuid.uuid4()), owner_id=job.owner_id)
    db_session.add(conversation)
    await db_session.flush()
    execution = ScheduleExecution(
        job_id=job.id,
        tick=NOON.isoformat(),
        conversation_id=conversation.id,
        dispatch_prompt=job.prompt,
        status="running",
        started_at=NOON,
    )
    db_session.add(execution)
    await db_session.commit()

    now = NOON + timedelta(minutes=16)
    assert await give_up_on_lost_runs(db_session, now=now, after=timedelta(minutes=15)) == 1
    [run] = await _executions(db_session, job.id)
    assert run.conversation_id == conversation.id and run.status == "failed"
    assert run.dispatch_prompt is None and "confirm" in (run.error or "")


@pytest.mark.parametrize(
    ("change", "reason"),
    [("deactivate", "owner_inactive"), ("remove", "owner_left_project"), ("demote", "project_read_only"), ("dispatch", None)],
)
async def test_project_dispatch_uses_current_access_after_provisioning(
    db_session: AsyncSession, test_user: dict, test_db_engine, monkeypatch, change: str, reason: str | None
) -> None:
    owner = test_user["id"]
    selection = await seed_selection(db_session, owner, "schedule-dispatch-test")
    project = Project(name="Scheduled project", created_by=owner)
    db_session.add(project)
    await db_session.flush()
    db_session.add(ProjectMember(project_id=project.id, user_id=owner, role="member"))
    await db_session.commit()
    job = await _job(db_session, owner, project_id=project.id)
    await poll(db_session, now=NOON)
    cid = str(uuid.uuid4())
    sessions = async_sessionmaker(test_db_engine, expire_on_commit=False)
    membership = (ProjectMember.project_id == project.id, ProjectMember.user_id == owner)

    async def provision(db, owner, payload, **kwargs):
        await db.commit()
        db.add(Conversation(id=cid, owner_id=owner, project_id=project.id, execution_snapshot=selection.snapshot()))
        await db.flush()
        db.add(SandboxInstance(conversation_id=cid, state="running", endpoint="http://sandbox.test"))
        await db.commit()
        async with sessions() as admin:
            if change == "deactivate":
                await admin.execute(update(User).where(User.id == owner).values(is_deleted=True))
            if change in ("remove", "deactivate"):
                await admin.execute(delete(ProjectMember).where(*membership))
            if change == "demote":
                await admin.execute(update(ProjectMember).where(*membership).values(role="viewer"))
            await admin.commit()
        return cid

    monkeypatch.setattr(scheduled_launcher, "create", provision)
    sent = []

    async def engine(request):
        sent.append(request)
        if change == "dispatch":
            async with sessions() as admin:
                await admin.execute(text("SET LOCAL lock_timeout = '100ms'"))
                with pytest.raises(DBAPIError) as blocked:
                    await admin.execute(update(ProjectMember).where(*membership).values(role="viewer"))
                assert getattr(blocked.value.orig, "sqlstate", None) == "55P03"
        return httpx.Response(200)

    driver = DockerSandboxDriver(deployment=f"schedule-{uuid.uuid4().hex}")
    async with httpx.AsyncClient(transport=httpx.MockTransport(engine)) as client:
        launch = scheduled_launcher.make_launcher(driver=driver, client=client)
        started = await start_queued(db_session, launch=launch, now=NOON)
    [run] = await _executions(db_session, job.id)
    assert (await _fresh(db_session, job)).disabled_reason == reason
    if reason is None:
        assert started == len(sent) == 1 and run.conversation_id == cid
    else:
        assert started == len(sent) == 0 and run.status == "cancelled"
        assert await db_session.scalar(select(Conversation.is_deleted).where(Conversation.id == cid))
        assert await db_session.scalar(select(SandboxInstance.state).where(SandboxInstance.conversation_id == cid)) == "removed"
