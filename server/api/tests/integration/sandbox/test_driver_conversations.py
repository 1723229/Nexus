"""The driver lists the conversations whose containers it started, for the reconciler to compare with the database."""

import os
import uuid

import docker
import pytest
from docker.errors import ImageNotFound, NotFound

from src.infrastructure.sandbox.docker_driver import LABEL_CONVERSATION, LABEL_DEPLOYMENT, DockerSandboxDriver, unavailable
from src.modules.sandbox.launch import LaunchSpec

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


def _deployment() -> str:
    return f"list-{uuid.uuid4().hex[:8]}"


async def test_a_started_container_is_listed_for_its_own_deployment_only(daemon: docker.DockerClient):
    mine = DockerSandboxDriver(deployment=_deployment(), client=daemon)
    other = DockerSandboxDriver(deployment=_deployment(), client=daemon)
    spec = LaunchSpec(conversation_id=uuid.uuid4().hex, image=IMAGE, labels={"nexus.test": "driver-list"})

    await mine.launch(spec)
    try:
        assert await mine.conversations() == [spec.conversation_id]
        assert await other.conversations() == []

        await mine.stop(spec.conversation_id)

        assert await mine.conversations() == []
    finally:
        try:
            daemon.containers.get(mine.container_name(spec.conversation_id)).remove(force=True)
        except NotFound:
            pass


async def test_a_deployment_with_no_containers_lists_nothing(daemon: docker.DockerClient):
    assert await DockerSandboxDriver(deployment=_deployment(), client=daemon).conversations() == []


async def test_two_deployments_can_run_and_stop_the_same_conversation_id(daemon: docker.DockerClient):
    mine = DockerSandboxDriver(deployment=_deployment(), client=daemon)
    other = DockerSandboxDriver(deployment=_deployment(), client=daemon)
    spec = LaunchSpec(conversation_id=uuid.uuid4().hex, image=IMAGE)
    try:
        first = await mine.launch(spec)
        second = await other.launch(spec)
        assert first.container_id != second.container_id
        await mine.stop(spec.conversation_id)
        assert await other.endpoint_of(spec.conversation_id) == second.endpoint
    finally:
        await mine.stop(spec.conversation_id)
        await other.stop(spec.conversation_id)


@pytest.mark.parametrize("legacy", [True, False])
@pytest.mark.parametrize("mismatch", [LABEL_DEPLOYMENT, LABEL_CONVERSATION])
async def test_foreign_labels_prevent_lookup_and_stop(daemon: docker.DockerClient, legacy: bool, mismatch: str):
    deployment, cid = _deployment(), uuid.uuid4().hex
    driver = DockerSandboxDriver(deployment=deployment, client=daemon)
    name = f"nexus-sandbox-{cid}" if legacy else driver.container_name(cid)
    labels = {LABEL_DEPLOYMENT: deployment, LABEL_CONVERSATION: cid, mismatch: "foreign"}
    container = daemon.containers.run(IMAGE, ["sleep", "60"], name=name, labels=labels, detach=True)
    try:
        assert await driver.endpoint_of(cid) is None
        await driver.stop(cid)
        container.reload()
        assert container.status == "running"
    finally:
        container.remove(force=True)


async def test_an_owned_legacy_container_keeps_its_network_address(daemon: docker.DockerClient):
    deployment, cid = _deployment(), uuid.uuid4().hex
    driver = DockerSandboxDriver(deployment=deployment, client=daemon, network="bridge")
    name = f"nexus-sandbox-{cid}"
    container = daemon.containers.run(
        IMAGE,
        ["sleep", "60"],
        name=name,
        labels={LABEL_DEPLOYMENT: deployment, LABEL_CONVERSATION: cid},
        detach=True,
        auto_remove=True,
    )
    try:
        adopted = await driver.launch(LaunchSpec(conversation_id=cid, image=IMAGE))
        assert adopted.container_id == container.id
        assert adopted.endpoint == await driver.endpoint_of(cid) == f"http://{name}:8000"
    finally:
        await driver.stop(cid)
