"""LocalTurns: a turn started here runs as a tracked task and ends; failures and shutdown leave no task behind."""

import asyncio
import logging

from src.modules.session.dispatch import LocalTurns


async def test_a_started_turn_runs_to_its_end_and_is_forgotten(harness, stored_turn):
    conversation_id = await harness.conversation()
    turn_id = await harness.prompt(conversation_id, "chunks hi")
    local = LocalTurns(harness.actor().run)

    assert local.start(turn_id) is True
    assert local.running() == [turn_id]
    await local.wait()
    await asyncio.sleep(0)

    assert (await stored_turn(turn_id)).status == "succeeded"
    assert local.running() == []


async def test_a_turn_already_running_here_is_not_started_again():
    release = asyncio.Event()
    calls = []

    async def run(turn_id):
        calls.append(turn_id)
        await release.wait()

    local = LocalTurns(run)

    assert [local.start(7), local.start(7), local.start(8)] == [True, False, True]
    await asyncio.sleep(0)
    release.set()
    await local.wait()
    await asyncio.sleep(0)
    assert local.start(7) is True
    await local.wait()

    assert calls.count(7) == 2
    assert calls.count(8) == 1


async def test_an_error_outside_the_actor_is_logged_and_leaves_nothing_behind(caplog):
    caplog.set_level(logging.ERROR)

    async def run(turn_id):
        raise RuntimeError("broke")

    local = LocalTurns(run)
    local.start(1)
    await local.wait()
    await asyncio.sleep(0)

    assert local.running() == []
    assert "turn 1 failed outside the actor" in caplog.text


async def test_stopping_cancels_running_turns_and_waits_for_them():
    started = asyncio.Event()

    async def run(turn_id):
        started.set()
        await asyncio.sleep(3600)

    local = LocalTurns(run)
    local.start(1)
    await asyncio.wait_for(started.wait(), 10)

    await local.stop()
    await asyncio.sleep(0)

    assert local.running() == []


async def test_waiting_and_stopping_with_nothing_running_return_at_once():
    local = LocalTurns(lambda turn_id: asyncio.sleep(0))

    await local.wait()
    await local.stop()

    assert local.running() == []
