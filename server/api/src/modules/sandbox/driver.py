"""What the rest of the app may ask of whatever runs a sandbox.

Phase 1 ships the local Docker driver. A runner later implements the same four calls
against its own daemon, and the gateways keep talking to ``endpoint`` either way.
"""

from typing import Protocol

from .launch import LaunchSpec, RunningSandbox


class SandboxImageMissing(RuntimeError):
    """The image selected for this sandbox is not available on its runner."""


class SandboxDriver(Protocol):
    """Starting, finding and stopping one conversation's container."""

    async def launch(self, spec: LaunchSpec) -> RunningSandbox:
        """Start the container a spec describes, or find the one already running."""
        ...

    async def stop(self, conversation_id: str) -> None:
        """Stop and remove the container serving a conversation, leaving its directories."""
        ...

    async def endpoint_of(self, conversation_id: str) -> str | None:
        """Where the conversation's container answers right now, or ``None``."""
        ...

    async def conversations(self) -> list[str]:
        """The conversations that have a container of this deployment on the daemon, running or not."""
        ...
