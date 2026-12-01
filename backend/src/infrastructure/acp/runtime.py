"""Where an ACP agent process runs.

The session bridge never starts a process itself.  It asks an ``ExecutionRuntime`` for an ``AcpTransport`` and
builds the ACP connection on top of its two asyncio streams, so a runtime that reaches the agent some other way
(a container exec, a sandbox API) only has to hand back the same things: a reader, a writer, the exit state and a
way to make the agent go away.

The SDK's ``ClientSideConnection`` checks its streams with ``isinstance`` against the asyncio stream classes, so
a runtime has to supply real asyncio streams.  Moving to the SDK's message-level ``Transport`` would lift that.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Protocol


class AcpTransport(Protocol):
    """A running agent: its stdio, how it ended, and the means to end it."""

    reader: asyncio.StreamReader
    writer: asyncio.StreamWriter

    @property
    def returncode(self) -> int | None: ...

    def stderr_tail(self) -> str:
        """The last part of what the agent wrote to stderr; drained continuously so the pipe never fills."""

    async def wait(self) -> int: ...

    async def close(self, grace: float = 2.0) -> None:
        """Close stdin, allow ``grace`` seconds to exit, then end the agent and everything it started."""


class ExecutionRuntime(Protocol):
    """Starts an agent from an argument vector, extra environment variables and a working directory.

    ``env`` holds the only variables the agent gets beyond a minimal default; an implementation must not add the
    host's own environment to it.
    """

    async def launch(self, argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> AcpTransport: ...
