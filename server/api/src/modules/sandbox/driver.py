"""What the rest of the app may ask of whatever runs a sandbox.

The local Docker driver supplies the resource inventory for its daemon.
"""

from dataclasses import dataclass
from typing import Protocol

from .launch import LaunchSpec, RunningSandbox


class SandboxImageMissing(RuntimeError):
    """The image selected for this sandbox is not available on its runner."""


@dataclass(frozen=True)
class RunnerInfo:
    cpu_millicores: int
    memory_mib: int
    memory_available_mib: int | None
    running_sandboxes: int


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

    async def info(self) -> RunnerInfo: ...
