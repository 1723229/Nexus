"""The callbacks an ACP agent makes into the platform, and nothing else.

The client advertises no file system and no terminal capability, so the agent does its own file and shell work (dsh was
verified not to call them) and nothing is proxied for it.  What is left:

- session_update: every update counts as a sign of life for the idle watchdog, then goes to the handler.
- request_permission: the handler decides, which can take as long as a person needs; the watchdog is kept quiet while
  it waits, because a person who has not answered yet is not a silent agent.
- create_elicitation: recorded through the handler and declined, since answering one is not supported yet.

``muted`` drops updates without handling them.  It is set while an agent replays a restored session (session/load),
because the conversation log already holds what is replayed.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Sequence
from typing import Any, Protocol, TypeVar

from acp.schema import (
    AllowedOutcome,
    DeclineElicitationResponse,
    DeniedOutcome,
    PermissionOption,
    RequestPermissionResponse,
    ToolCallUpdate,
)

from .idle import ActivityClock

logger = logging.getLogger(__name__)
T = TypeVar("T")
KEEPALIVE_SECONDS = 5.0


class Handlers(Protocol):
    """What the platform does with what the agent sends."""

    async def update(self, update: Any) -> None: ...

    async def permission(self, tool_call: ToolCallUpdate, options: Sequence[PermissionOption]) -> str | None:
        """The id of the option chosen, or None when the request is cancelled."""

    async def elicitation(self, message: str, mode: Any) -> None: ...


class BridgeClient:
    """The ACP client object of one connection."""

    def __init__(self, clock: ActivityClock, handlers: Handlers, *, keepalive: float = KEEPALIVE_SECONDS) -> None:
        self._clock = clock
        self._handlers = handlers
        self._keepalive = keepalive
        self.muted = False

    async def session_update(self, session_id: str, update: Any, **_: Any) -> None:
        self._clock.touch()
        if not self.muted:
            await self._handlers.update(update)

    async def request_permission(
        self, session_id: str, tool_call: ToolCallUpdate, options: list[PermissionOption], **_: Any
    ) -> RequestPermissionResponse:
        self._clock.touch()
        chosen: str | None
        try:
            chosen = await self._while_alive(self._handlers.permission(tool_call, options))
        except Exception:
            # Fail closed: a handler that broke must not approve anything.
            logger.exception("the permission handler failed; the request is cancelled")
            chosen = None
        if chosen is None or chosen not in {option.option_id for option in options}:
            return RequestPermissionResponse(outcome=DeniedOutcome())
        # A selected reject option is still a selection; the option kind tells the agent what it means.
        return RequestPermissionResponse(outcome=AllowedOutcome(option_id=chosen))

    async def create_elicitation(self, message: str, mode: Any, **_: Any) -> DeclineElicitationResponse:
        self._clock.touch()
        try:
            await self._handlers.elicitation(message, mode)
        except Exception:
            logger.exception("the elicitation handler failed")
        return DeclineElicitationResponse()

    async def _while_alive(self, work: Awaitable[T]) -> T:
        """Await work, touching the activity clock while it runs; work is cancelled when this wait is."""
        task = asyncio.ensure_future(work)
        try:
            while True:
                done, _ = await asyncio.wait({task}, timeout=self._keepalive)
                self._clock.touch()
                if done:
                    return task.result()
        finally:
            if not task.done():
                task.cancel()
