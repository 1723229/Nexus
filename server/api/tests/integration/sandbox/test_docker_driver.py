"""The Docker driver against a real daemon and the built sandbox image."""

import asyncio
import os
import uuid
from pathlib import Path

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound

from src.infrastructure.sandbox.docker_driver import (
    LABEL_CONVERSATION,
    LABEL_DEPLOYMENT,
    DockerSandboxDriver,
    unavailable,
)
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")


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


@pytest.fixture
def state_dir(tmp_path: Path) -> Path:
    """A directory the container's user 10001 can write, at the same path on both sides."""
    state = tmp_path / "state"
    state.mkdir()
    state.chmod(0o777)

    return state


@pytest.fixture
def spec(state_dir: Path) -> LaunchSpec:
    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        cpu_millicores=500,
        memory_mib=768,
        pids_limit=256,
        environment={"NEXUS_SESSION_API_KEYS_0": "test-session-key"},
        mounts=(Mount(source=str(state_dir), target=str(state_dir)),),
        labels={"nexus.test": "driver"},
    )


@pytest_asyncio.fixture
async def driver(daemon: docker.DockerClient, spec: LaunchSpec):
    driver = DockerSandboxDriver(deployment="test", client=daemon)
    yield driver

    try:
        daemon.containers.get(driver.container_name(spec.conversation_id)).remove(force=True)
    except NotFound:
        pass


async def _wait_alive(endpoint: str) -> None:
    async with httpx.AsyncClient(timeout=3) as http:
        for _ in range(90):
            try:
                if (await http.get(f"{endpoint}/alive")).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)

    pytest.fail(f"the engine at {endpoint} did not answer /alive within 90 seconds")


async def test_conversation_snapshot_survives_removal_after_list(daemon, monkeypatch):
    deployment = uuid.uuid4().hex
    driver = DockerSandboxDriver(deployment=deployment, client=daemon)
    container = daemon.containers.create(IMAGE, labels={LABEL_DEPLOYMENT: deployment, LABEL_CONVERSATION: "removed"})
    original = daemon.api.containers

    def list_then_remove(**kwargs):
        snapshot = original(**kwargs)
        container.remove()
        return snapshot

    try:
        monkeypatch.setattr(daemon.api, "containers", list_then_remove)
        assert await driver.conversations() == ["removed"]
    finally:
        try:
            container.remove()
        except NotFound:
            pass


async def test_the_engine_answers_inside_a_locked_down_container(driver, spec, daemon):
    running = await driver.launch(spec)
    await _wait_alive(running.endpoint)

    inspected = daemon.api.inspect_container(running.container_id)
    config, host = inspected["Config"], inspected["HostConfig"]

    assert config["User"] == "10001:10001"
    assert "ALL" in host["CapDrop"]
    assert any(option.startswith("no-new-privileges") for option in host["SecurityOpt"])
    assert host["Init"] is True
    assert host["Memory"] == 768 * 1024 * 1024
    assert host["NanoCpus"] == 500_000_000
    assert host["PidsLimit"] == 256
    assert config["Labels"][LABEL_CONVERSATION] == spec.conversation_id
    assert config["Labels"][LABEL_DEPLOYMENT] == "test"
    assert [binding["HostIp"] for binding in host["PortBindings"]["8000/tcp"]] == ["127.0.0.1"]


async def test_launching_twice_answers_the_same_container(driver, spec):
    first = await driver.launch(spec)
    second = await driver.launch(spec)

    assert second.container_id == first.container_id
    assert second.endpoint == first.endpoint
    assert await driver.endpoint_of(spec.conversation_id) == first.endpoint


async def test_a_stopped_container_is_gone_and_its_directories_serve_the_next_one(driver, spec, daemon, state_dir):
    running = await driver.launch(spec)
    await _wait_alive(running.endpoint)

    written = daemon.containers.get(running.container_id).exec_run(["sh", "-c", f"echo kept > {state_dir}/marker"])
    assert written.exit_code == 0, written.output

    await driver.stop(spec.conversation_id)

    with pytest.raises(NotFound):
        daemon.containers.get(driver.container_name(spec.conversation_id))
    assert await driver.endpoint_of(spec.conversation_id) is None
    assert (state_dir / "marker").read_text().strip() == "kept"

    rebuilt = await driver.launch(spec)
    await _wait_alive(rebuilt.endpoint)

    assert rebuilt.container_id != running.container_id
    seen = daemon.containers.get(rebuilt.container_id).exec_run(["cat", f"{state_dir}/marker"])
    assert seen.output.decode().strip() == "kept"
