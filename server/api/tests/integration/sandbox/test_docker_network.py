"""The Docker driver on a shared network: the engine is reached by the container's name, and nothing is published."""

import asyncio
import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import docker
import pytest
from docker.errors import ImageNotFound, NotFound

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.sandbox.launch import LaunchSpec, Mount

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
ALIVE_SECONDS = 90
PROBE = (
    "import sys, urllib.request\n"
    "try:\n"
    "    print(urllib.request.urlopen(sys.argv[1], timeout=3).status)\n"
    "except Exception as error:\n"
    "    print('error', type(error).__name__)\n"
)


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
def network(daemon: docker.DockerClient) -> Iterator[str]:
    name = f"nexus-test-net-{uuid.uuid4().hex[:8]}"
    daemon.networks.create(name, labels={"nexus.test": "network"})
    yield name

    try:
        daemon.networks.get(name).remove()
    except NotFound:
        pass


@pytest.fixture
def spec(tmp_path: Path) -> LaunchSpec:
    state = tmp_path / "state"
    state.mkdir()
    state.chmod(0o777)

    return LaunchSpec(
        conversation_id=uuid.uuid4().hex,
        image=IMAGE,
        cpu_millicores=500,
        memory_mib=768,
        pids_limit=256,
        environment={"NEXUS_SESSION_API_KEYS_0": "test-session-key"},
        mounts=(Mount(source=str(state), target=str(state)),),
        labels={"nexus.test": "network"},
    )


def _from_the_network(daemon: docker.DockerClient, network: str, url: str) -> str:
    """What a second container on the same network gets when it asks for the url."""
    output = daemon.containers.run(
        image=IMAGE,
        command=["python3", "-c", PROBE, url],
        network=network,
        remove=True,
        entrypoint="",
        labels={"nexus.test": "network"},
    )

    return str(output.decode()).strip()


async def test_the_engine_answers_by_name_on_the_network_and_publishes_no_port(daemon, network, spec):
    driver = DockerSandboxDriver(deployment="test", client=daemon, network=network)
    try:
        running = await driver.launch(spec)

        assert running.endpoint == f"http://{driver.container_name(spec.conversation_id)}:8000"
        assert await driver.endpoint_of(spec.conversation_id) == running.endpoint
        inspected = daemon.api.inspect_container(running.container_id)
        assert not inspected["HostConfig"]["PortBindings"]
        assert network in inspected["NetworkSettings"]["Networks"]

        answer = ""
        for _ in range(ALIVE_SECONDS):
            answer = await asyncio.to_thread(_from_the_network, daemon, network, f"{running.endpoint}/alive")
            if answer == "200":
                break
            await asyncio.sleep(1)
        assert answer == "200", answer
    finally:
        await driver.stop(spec.conversation_id)


async def test_a_container_on_another_network_cannot_reach_it(daemon, network, spec):
    other = f"nexus-test-net-{uuid.uuid4().hex[:8]}"
    daemon.networks.create(other, labels={"nexus.test": "network"})
    driver = DockerSandboxDriver(deployment="test", client=daemon, network=network)
    try:
        running = await driver.launch(spec)
        inside = False
        for _ in range(ALIVE_SECONDS):
            if await asyncio.to_thread(_from_the_network, daemon, network, f"{running.endpoint}/alive") == "200":
                inside = True
                break
            await asyncio.sleep(1)
        assert inside

        outside = await asyncio.to_thread(_from_the_network, daemon, other, f"{running.endpoint}/alive")

        assert outside.startswith("error"), outside
    finally:
        await driver.stop(spec.conversation_id)
        daemon.networks.get(other).remove()
