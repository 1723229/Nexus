"""The idle watchdog: activity keeps a turn alive, silence ends it, and the prompt is never cancelled for it."""

import asyncio
import contextlib

import pytest

from src.infrastructure.acp.idle import ActivityClock, IdleTimeoutError, wait_until_idle


async def test_a_finished_prompt_returns_its_result():
    prompt = asyncio.ensure_future(asyncio.sleep(0.05, result="done"))

    assert await wait_until_idle(prompt, ActivityClock(), 5) == "done"


async def test_a_failed_prompt_raises_its_own_error():
    async def fail():
        raise ValueError("prompt failed")

    with pytest.raises(ValueError, match="prompt failed"):
        await wait_until_idle(asyncio.ensure_future(fail()), ActivityClock(), 5)


async def test_silence_raises_and_leaves_the_prompt_running():
    prompt = asyncio.ensure_future(asyncio.sleep(5))

    with pytest.raises(IdleTimeoutError):
        await wait_until_idle(prompt, ActivityClock(), 0.2)

    assert not prompt.done()
    prompt.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await prompt


async def test_activity_keeps_a_long_turn_alive():
    clock = ActivityClock()
    prompt = asyncio.ensure_future(asyncio.sleep(0.6, result="done"))

    async def keep_alive():
        for _ in range(6):
            await asyncio.sleep(0.1)
            clock.touch()

    keeper = asyncio.ensure_future(keep_alive())

    assert await wait_until_idle(prompt, clock, 0.3) == "done"
    await keeper
