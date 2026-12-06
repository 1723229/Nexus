"""A project conversation sees the project's memory at the place the engine reads it, in a real container."""

import os
import uuid
from pathlib import Path
from typing import Any
from uuid import uuid4

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from nexus.agent_server.persistence.store import FileSettingsStore
from sqlalchemy.ext.asyncio import AsyncSession

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.creation import Provisioning, create
from src.modules.conversation.launch import session_dirs
from src.modules.conversation.schemas import ConversationCreate
from src.modules.model.personal import user_dir
from src.modules.project.memory import project_memory_dir
from src.modules.project.models import Project, ProjectMember, ProjectMemberRole
from tests.model_routing import seed_selection

pytestmark = pytest.mark.asyncio

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
MASTER = "creation-project-memory-master-key-of-at-least-32-bytes"
TOKEN = "project-remembered-token-52"


@pytest.fixture(scope="module")
def daemon() -> docker.DockerClient:
    reason = unavailable()
    if reason is not None:
        pytest.fail(f"the Docker daemon cannot be used: {reason}")

    client = docker.from_env()
    try:
        client.images.get(IMAGE)
    except ImageNotFound:
        pytest.fail(f"{IMAGE} is not built on this host; run sandbox/build.sh from the repository root")

    return client


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient):
    deployment = f"test-conversation-{uuid4().hex}"
    yield DockerSandboxDriver(deployment=deployment, client=daemon)

    for container in daemon.containers.list(all=True, sparse=True, filters={"label": f"nexus.deployment={deployment}"}):
        try:
            container.remove(force=True)
        except NotFound:
            pass


def _write_memory_switch(directory: Path, on: bool) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    diff: dict[str, Any] = {"agent_kind": "acp", "acp_server": "claude-code", "agent_context": {"load_memory": on}}

    def apply(settings: Any) -> Any:
        settings.update({"agent_settings_diff": diff})

        return settings

    FileSettingsStore(directory).update(apply)


async def _project(db: AsyncSession, owner: int) -> int:
    project = Project(name=f"memory-{uuid.uuid4().hex[:8]}", created_by=owner)
    db.add(project)
    await db.commit()
    db.add(ProjectMember(project_id=project.id, user_id=owner, role=ProjectMemberRole.MAINTAINER.value))
    await db.commit()

    return int(project.id)


async def _create(
    db: AsyncSession, user: int, driver: DockerSandboxDriver, data_dir: Path, *, on: bool, project: int | None
) -> str:
    await seed_selection(db, user, MASTER)
    _write_memory_switch(user_dir(str(data_dir), user), on)
    config = Provisioning(image=IMAGE, data_dir=str(data_dir), master_key=MASTER, max_live=50, max_per_user=50)

    async with httpx.AsyncClient(timeout=30) as client:
        return await create(
            db,
            user,
            ConversationCreate(project_id=project),
            driver=driver,
            config=config,
            client=client,
        )


async def test_a_project_conversation_mounts_only_its_owners_memory(
    db_session: AsyncSession, test_user: dict, driver, daemon: docker.DockerClient, tmp_path: Path
):
    project = await _project(db_session, test_user["id"])
    shared = project_memory_dir(str(tmp_path), project)
    shared.mkdir(parents=True)
    (shared / "MEMORY.md").write_text(f"{TOKEN}\n")

    conversation_id = await _create(db_session, test_user["id"], driver, tmp_path, on=True, project=project)
    container = daemon.containers.get(driver.container_name(conversation_id))
    personal_mount = session_dirs(str(tmp_path), conversation_id).memory_mount
    mounts = {m["Destination"]: m["Source"] for m in container.attrs["Mounts"]}
    assert str(personal_mount) in mounts
    assert "/workspace/.nexus/memory" not in mounts
    wrote = container.exec_run(["sh", "-c", f"echo private-note > {personal_mount}/note.md"])
    assert wrote.exit_code == 0
    assert (user_dir(str(tmp_path), test_user["id"]) / "memory" / "note.md").read_text().strip() == "private-note"
    assert not (shared / "note.md").exists()


async def test_with_the_switch_off_the_projects_memory_is_not_in_the_container(
    db_session: AsyncSession, test_user: dict, driver, daemon: docker.DockerClient, tmp_path: Path
):
    project = await _project(db_session, test_user["id"])
    shared = project_memory_dir(str(tmp_path), project)
    shared.mkdir(parents=True)
    (shared / "MEMORY.md").write_text(f"{TOKEN}\n")

    conversation_id = await _create(db_session, test_user["id"], driver, tmp_path, on=False, project=project)
    container = daemon.containers.get(driver.container_name(conversation_id))

    seen = container.exec_run(["cat", "/workspace/.nexus/memory/MEMORY.md"])

    assert seen.exit_code != 0
    assert TOKEN not in seen.output.decode()


async def test_a_conversation_outside_any_project_gets_no_project_memory(
    db_session: AsyncSession, test_user: dict, driver, daemon: docker.DockerClient, tmp_path: Path
):
    conversation_id = await _create(db_session, test_user["id"], driver, tmp_path, on=True, project=None)
    container = daemon.containers.get(driver.container_name(conversation_id))

    listed = container.exec_run(["ls", "-A", "/workspace"])

    assert listed.exit_code == 0, listed.output[:300]
    assert ".nexus" not in listed.output.decode().split()
    assert not (tmp_path / "projects").exists()
