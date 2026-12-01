"""Idle watchdog for a prompt turn.

Ported from OpenHands software-agent-sdk (MIT), openhands-sdk/openhands/sdk/agent/acp_agent.py:
``_OpenHandsACPBridge.arm_activity_clock`` and ``ACPAgent._await_with_idle_deadline``.  Changes: a standalone
clock, and the prompt is a future the caller owns, so a timeout leaves it running for the caller to cancel
through ``session/cancel`` and drain.

Any ``session_update`` from the agent counts as progress, so a steadily working agent runs as long as it keeps
making progress, while a silent one is cut off after the idle window.
"""

from __future__ import annotations

import asyncio
import time
from typing import TypeVar

T = TypeVar("T")


class IdleTimeoutError(TimeoutError):
    """The agent produced nothing for the whole idle window."""


class ActivityClock:
    """Monotonic time of the agent's last sign of life."""

    def __init__(self) -> None:
        self._last = time.monotonic()

    def touch(self) -> None:
        self._last = time.monotonic()

    def idle_seconds(self) -> float:
        return time.monotonic() - self._last


async def wait_until_idle(prompt: asyncio.Future[T], clock: ActivityClock, idle_limit: float) -> T:
    """Wait for ``prompt``; raise ``IdleTimeoutError`` after ``idle_limit`` seconds without activity.

    ``asyncio.wait`` drives the polling, so an elapsed slice never cancels the prompt, and a timeout leaves
    ``prompt`` running.
    """
    while True:
        remaining = idle_limit - clock.idle_seconds()
        if remaining <= 0:
            raise IdleTimeoutError(f"The ACP agent was silent for {idle_limit:g} seconds")
        await asyncio.wait({prompt}, timeout=remaining)
        if prompt.done():
            return prompt.result()
