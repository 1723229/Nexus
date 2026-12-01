"""The turn tasks on the real test-stack PostgreSQL: dispatching in local mode, refusing an unknown mode, reclaiming.

The taskiq mode needs a running broker and a worker process, and belongs to the end-to-end tests of the transport.
"""

from datetime import UTC, datetime

import pytest

from src.modules.session import tasks, turns
from src.modules.session.dispatch import LocalTurns

T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def test_in_local_mode_the_turn_is_run_by_this_process(harness, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks hi")
    local = LocalTurns(harness.actor().run)

    await tasks.dispatch_turn(turn_id, mode="local", local=local)
    await local.wait()

    assert (await stored_turn(turn_id)).status == "succeeded"
    (reply,) = await harness.replies(conversation_id)
    assert reply.content == "hi"


async def test_the_mode_is_matched_without_regard_to_case(harness, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks hi")
    local = LocalTurns(harness.actor().run)

    await tasks.dispatch_turn(turn_id, mode="LOCAL", local=local)
    await local.wait()

    assert (await stored_turn(turn_id)).status == "succeeded"


async def test_a_mode_nobody_knows_is_refused_and_nothing_is_started():
    started = []

    async def run(turn_id):
        started.append(turn_id)

    local = LocalTurns(run)

    with pytest.raises(ValueError, match="RUN_EXECUTION_MODE") as caught:
        await tasks.dispatch_turn(1, mode="carrier-pigeon", local=local)

    assert "carrier-pigeon" in str(caught.value)
    assert local.running() == []
    assert started == []


async def test_the_reclaim_fails_a_stalled_turn_and_leaves_its_reply_and_event(
    harness, in_session, session_factory, stored_turn
):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks never")
    assert await in_session(turns.claim, turn_id, "gone", now=T0) is not None

    reclaimed = await tasks.reclaim_stalled(session_factory)

    assert turn_id in reclaimed
    turn = await stored_turn(turn_id)
    assert (turn.status, turn.error_code) == ("failed", "lease_expired")
    (reply,) = await harness.replies(conversation_id)
    assert (reply.content, reply.error, reply.turn_id) == ("", turn.error_message, turn_id)
    assert harness.kinds(await harness.events(conversation_id)) == ["turn_finished"]
    assert turn_id not in await tasks.reclaim_stalled(session_factory)


async def test_the_reclaim_leaves_a_turn_that_is_alive_alone(harness, in_session, session_factory, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks hi")
    assert await in_session(turns.claim, turn_id, "alive") is not None

    reclaimed = await tasks.reclaim_stalled(session_factory)

    assert turn_id not in reclaimed
    assert (await stored_turn(turn_id)).status == "running"
    assert await harness.replies(conversation_id) == []
