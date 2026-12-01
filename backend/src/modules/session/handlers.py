"""What the agent's callbacks become during one turn: updates are recorded, permission requests go through the gate.

This is the platform's side of BridgeClient.  It holds no state of its own, since the recorder and the gate know the turn.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from acp.schema import PermissionOption, ToolCallUpdate

from .permissions import PermissionGate
from .recorder import TurnRecorder


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(by_alias=True, exclude_none=True, mode="json")
    return value


class TurnHandlers:
    def __init__(self, recorder: TurnRecorder, gate: PermissionGate) -> None:
        self._recorder = recorder
        self._gate = gate

    async def update(self, update: Any) -> None:
        await self._recorder.update(update)

    async def permission(self, tool_call: ToolCallUpdate, options: Sequence[PermissionOption]) -> str | None:
        return await self._gate.ask(tool_call, options)

    async def elicitation(self, message: str, mode: Any) -> None:
        """Answering one is not supported yet, so it is only recorded; the bridge declines it."""
        await self._recorder.note("elicitation_requested", {"message": message, "mode": _plain(mode)})
