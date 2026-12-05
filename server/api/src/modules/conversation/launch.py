"""What a conversation's container starts with, and what its engine is asked to create.

Pure: the directories are named here and made by ``prepare``, and the keys, the secrets and the
model come in as arguments, so a test sees the whole launch without a daemon.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..gateway.keys import secret_key, session_key
from ..project.memory import project_memory_dir as project_memory_dir
from ..sandbox.launch import LaunchSpec, Mount

WORKSPACE = "/workspace"
PROJECT_MEMORY_TARGET = f"{WORKSPACE}/.nexus/memory"
"""Where the engine reads a project's memory index: under the working directory."""


@dataclass(frozen=True)
class SessionDirs:
    """The directories one conversation keeps on the data volume, which a rebuilt container finds again."""

    root: Path

    @property
    def state(self) -> Path:
        return self.root / "state"

    @property
    def conversations(self) -> Path:
        return self.state / "conversations"

    @property
    def persistence(self) -> Path:
        return self.state / "persistence"

    @property
    def home(self) -> Path:
        return self.state / "home"

    @property
    def workspace(self) -> Path:
        return self.root / "workspace"

    @property
    def memory_mount(self) -> Path:
        """Where the engine reads the user's memory, which is where the user's memory directory is mounted."""
        return self.persistence / "memory"

    @property
    def project_memory_mount(self) -> Path:
        """The mount point of the project's memory, seen from the host inside the workspace directory."""
        return self.workspace / ".nexus" / "memory"


def session_dirs(data_dir: str, conversation_id: str) -> SessionDirs:
    """Where the conversation's directories are, under the data volume."""
    return SessionDirs(Path(data_dir) / "sessions" / conversation_id)


def prepare(dirs: SessionDirs, memory: Path | None = None, project_memory: Path | None = None) -> None:
    """Make the directories, writable by the container's user, which is not the API's.

    ``memory`` is the user's memory directory on the volume; it is made here so the mount has a source.
    """
    paths = [dirs.conversations, dirs.persistence, dirs.home, dirs.workspace]
    if memory is not None:
        paths += [memory, dirs.memory_mount]
    if project_memory is not None:
        paths += [project_memory, dirs.workspace / ".nexus", dirs.project_memory_mount]

    for path in paths:
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(0o777)

    dirs.state.chmod(0o777)


def launch_spec(
    *,
    conversation_id: str,
    image: str,
    dirs: SessionDirs,
    master_key: str,
    key_generation: int,
    memory: Path | None = None,
    project_memory: Path | None = None,
    skill_dirs: tuple[Path, ...] = (),
    cpu_millicores: int | None = None,
    memory_mib: int | None = None,
    pids_limit: int | None = None,
    environment: dict[str, str] | None = None,
) -> LaunchSpec:
    """The container for a conversation: its own keys, its own directories, and the user's memory if asked.

    ``skill_dirs`` are the published skill versions on the volume, each mounted read-only where it is.
    """
    mounts = [
        Mount(source=str(dirs.state), target=str(dirs.state)),
        Mount(source=str(dirs.workspace), target=WORKSPACE),
    ]
    if memory is not None:
        mounts.append(Mount(source=str(memory), target=str(dirs.memory_mount)))
    if project_memory is not None:
        mounts.append(Mount(source=str(project_memory), target=PROJECT_MEMORY_TARGET))
    for skill_dir in skill_dirs:
        mounts.append(Mount(source=str(skill_dir), target=str(skill_dir), read_only=True))

    defaults = LaunchSpec(conversation_id=conversation_id, image=image)

    return LaunchSpec(
        conversation_id=conversation_id,
        image=image,
        cpu_millicores=defaults.cpu_millicores if cpu_millicores is None else cpu_millicores,
        memory_mib=defaults.memory_mib if memory_mib is None else memory_mib,
        pids_limit=defaults.pids_limit if pids_limit is None else pids_limit,
        environment={
            **(environment or {}),
            "NEXUS_SANDBOX_LOCAL_LEASE": "1",
            "NEXUS_SESSION_API_KEYS_0": session_key(master_key, conversation_id, key_generation),
            "NEXUS_SECRET_KEY": secret_key(master_key, conversation_id),
            "NEXUS_CONVERSATIONS_PATH": str(dirs.conversations),
            "NEXUS_PERSISTENCE_DIR": str(dirs.persistence),
            "HOME": str(dirs.home),
        },
        mounts=tuple(mounts),
    )


def engine_request(
    *,
    conversation_id: str,
    agent_kind: str,
    model: str | None,
    tags: dict[str, str],
    secrets: dict[str, str],
    memory: bool = False,
    mcp_config: dict[str, dict[str, Any]] | None = None,
    skills: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The body the engine is asked to create the conversation with, every field written by the API.

    ``memory`` asks the engine to load the persistent memory index into the agent's prompt.
    ``mcp_config`` is the servers the conversation starts with, already merged and with their secrets in place.
    ``skills`` are the skills it starts with: name, description and the body of SKILL.md.
    """
    agent: dict[str, Any] = {"agent_kind": "acp", "acp_server": agent_kind}
    if model is not None:
        agent["acp_model"] = model
    if memory:
        agent["agent_context"] = {"load_memory": True}
    if mcp_config:
        agent["mcp_config"] = mcp_config

    request: dict[str, Any] = {
        "conversation_id": conversation_id,
        "workspace": {"working_dir": WORKSPACE},
        "agent_settings": agent,
        "tags": tags,
        "secrets": {name: {"kind": "StaticSecret", "value": value} for name, value in secrets.items()},
    }
    if skills:
        request["agent_launch_additions"] = {"skills": skills}

    return request
