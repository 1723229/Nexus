"""Running one fire of a schedule on the real test-stack PostgreSQL.

The turn is handed to a recorder instead of a runner, because what happens to a turn once it is queued belongs to the
actor tests, and this file is about what a fire leaves behind: the conversation, its message, the turn and the execution.
"""

import asyncio
from datetime import UTC, datetime

from sqlalchemy import select

from src.modules.conversation.models import Conversation, ConversationMessage
from src.modules.schedule.execution import conversation_of, execute, manual_tick
from src.modules.schedule.models import ScheduleExecution, ScheduleJob
from src.modules.session.models import SessionTurn

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


class Handed:
    def __init__(self) -> None:
        self.turn_ids: list[int] = []

    async def __call__(self, turn_id: int) -> None:
        self.turn_ids.append(turn_id)


async def _execution(session_factory, job_id: int, tick: str) -> ScheduleExecution:
    async with session_factory() as db:
        row = await db.scalar(
            select(ScheduleExecution).where(ScheduleExecution.job_id == job_id, ScheduleExecution.tick == tick)
        )
    assert row is not None
    return row


async def test_a_fire_makes_a_conversation_with_the_prompt_and_a_queued_turn(session_factory, make_job, add_execution):
    job_id = await make_job(name="Morning", prompt="Summarise the news")
    await add_execution(job_id, "t1", "queued")
    handed = Handed()

    turn_id = await execute(session_factory, job_id, "t1", dispatch=handed)

    assert turn_id is not None and handed.turn_ids == [turn_id]
    conversation_id = await conversation_of(session_factory, turn_id)
    assert conversation_id is not None
    async with session_factory() as db:
        conversation = await db.get(Conversation, conversation_id)
        messages = list(
            await db.scalars(select(ConversationMessage).where(ConversationMessage.conversation_id == conversation_id))
        )
        turn = await db.get(SessionTurn, turn_id)
    assert conversation is not None and conversation.title == "Schedule: Morning"
    assert [(message.role, message.content) for message in messages] == [("user", "Summarise the news")]
    assert turn is not None and turn.status == "queued" and turn.input_message_id == messages[0].message_id
    row = await _execution(session_factory, job_id, "t1")
    assert (row.status, row.turn_id) == ("running", turn_id)
    assert row.started_at is not None


async def test_a_message_delivered_many_times_runs_the_fire_once(session_factory, make_job, add_execution):
    job_id = await make_job()
    await add_execution(job_id, "t1", "queued")
    handed = Handed()

    results = await asyncio.gather(*(execute(session_factory, job_id, "t1", dispatch=handed) for _ in range(6)))

    assert len([result for result in results if result is not None]) == 1
    assert len(handed.turn_ids) == 1
    async with session_factory() as db:
        conversations = list(await db.scalars(select(Conversation).where(Conversation.title == "Schedule: job")))
        mine = [item for item in conversations if item.project_id == (await db.get(ScheduleJob, job_id)).project_id]
    assert len(mine) == 1


async def test_a_fire_with_no_execution_row_does_nothing(session_factory, make_job):
    job_id = await make_job()
    handed = Handed()

    assert await execute(session_factory, job_id, "nothing-queued", dispatch=handed) is None
    assert handed.turn_ids == []


async def test_a_job_stopped_since_the_fire_ends_it_as_skipped(session_factory, make_job, add_execution):
    job_id = await make_job(enabled=False)
    await add_execution(job_id, "t1", "queued")
    handed = Handed()

    assert await execute(session_factory, job_id, "t1", dispatch=handed) is None

    row = await _execution(session_factory, job_id, "t1")
    assert (row.status, row.error_code) == ("skipped", "job_stopped")
    assert handed.turn_ids == []


async def test_a_manual_run_goes_ahead_when_the_job_is_stopped(session_factory, make_job, add_execution):
    job_id = await make_job(enabled=False)
    tick = manual_tick()
    await add_execution(job_id, tick, "queued")
    handed = Handed()

    turn_id = await execute(session_factory, job_id, tick, dispatch=handed)

    assert turn_id is not None and handed.turn_ids == [turn_id]


async def test_a_provider_that_is_not_there_fails_the_fire_with_its_code(session_factory, make_job, add_execution):
    job_id = await make_job(provider="no-such-provider", provider_explicit=True)
    await add_execution(job_id, "t1", "queued")
    handed = Handed()

    assert await execute(session_factory, job_id, "t1", dispatch=handed) is None

    row = await _execution(session_factory, job_id, "t1")
    assert (row.status, row.error_code) == ("failed", "provider_unavailable")
    assert handed.turn_ids == []


async def test_a_turn_that_could_not_be_handed_over_fails_the_fire_and_is_cancelled(session_factory, make_job, add_execution):
    job_id = await make_job()
    await add_execution(job_id, "t1", "queued")

    async def refuse(turn_id: int) -> None:
        raise ConnectionError("the broker is down")

    assert await execute(session_factory, job_id, "t1", dispatch=refuse) is None

    row = await _execution(session_factory, job_id, "t1")
    assert (row.status, row.error_code) == ("failed", "dispatch_failed")
    assert "broker is down" in (row.error_message or "")
    assert row.turn_id is not None
    async with session_factory() as db:
        turn = await db.get(SessionTurn, row.turn_id)
    assert turn is not None and turn.status == "cancelled"
