"""What it takes to start one conversation's container, resolved ahead of launch.

A ``LaunchSpec`` is the whole answer: image, limits, mounts, environment and the labels
the reconciler finds the container by. It is built once per conversation, from the
profile and the resolved skills and MCP servers, and nothing reads the database while a
driver is launching it.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Mount:
    """One host directory the container sees, at the same absolute path inside it."""

    source: str
    target: str
    read_only: bool = False


@dataclass(frozen=True)
class LaunchSpec:
    """Everything a driver needs to start, and later recognise, one sandbox."""

    conversation_id: str
    image: str

    cpu_millicores: int = 1500
    memory_mib: int = 2048
    pids_limit: int = 512

    environment: dict[str, str] = field(default_factory=dict)
    mounts: tuple[Mount, ...] = ()
    labels: dict[str, str] = field(default_factory=dict)

    @property
    def host_port(self) -> int:
        """The engine's port, published on a loopback address the API picks."""
        return 8000


@dataclass(frozen=True)
class RunningSandbox:
    """What a driver answers once a container is up."""

    container_id: str
    endpoint: str
    image_digest: str | None = None
