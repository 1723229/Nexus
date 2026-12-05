"""Sandbox profiles through two real workers, a real login and a real Docker build.

A profile is built from the platform's own sandbox image, so the build here is a real one on the daemon.
A conversation started from the profile runs that image under the profile's limits.
"""

import asyncio
import os
import time

import httpx
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import select

from src.modules.conversation.models import Conversation
from src.modules.model.models import ModelEndpoint
from src.modules.model.sealing import seal
from src.modules.sandbox.models import SandboxProfile

MASTER = "gateway-e2e-secret-key-of-at-least-32-bytes"
PATH = "/api/sandbox-profiles"
# The same image the API under test is configured with (see conftest's SANDBOX_IMAGE).
BASE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
BUILD_TIMEOUT_SECONDS = 300

GOOD = {
    "name": "with-hello",
    "description": "adds a file",
    "dockerfile": f"FROM {BASE}\nCOPY hello.txt /tmp/hello.txt\n",
    "build_files": {"hello.txt": "hello from the profile\n"},
    "environment": {"FROM_PROFILE": "yes"},
    "cpu_millicores": 1000,
    "memory_mib": 768,
    "pids_limit": 256,
}


@pytest_asyncio.fixture
async def cleanup(gateway_daemon):
    """Images and containers a test made; removed afterwards."""
    made: dict[str, list[str]] = {"images": [], "containers": []}

    yield made

    for name in made["containers"]:
        try:
            gateway_daemon.containers.get(name).remove(force=True)
        except NotFound:
            pass
    for tag in made["images"]:
        try:
            gateway_daemon.images.remove(tag, force=True)
        except (ImageNotFound, NotFound):
            pass


async def _built(admin: httpx.AsyncClient, profile_id: int) -> dict:
    deadline = time.monotonic() + BUILD_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        found = (await admin.get(f"{PATH}/{profile_id}")).json()
        if found["build_status"] in {"ready", "failed"}:
            return dict(found)
        await asyncio.sleep(2)

    raise AssertionError("the build did not finish in time")


async def test_somebody_signed_out_reaches_none_of_it(live):
    async with httpx.AsyncClient(base_url=live.base, timeout=30) as anonymous:
        assert (await anonymous.get(PATH)).status_code == 401
        assert (await anonymous.post(PATH, json=GOOD)).status_code == 401
        assert (await anonymous.post(f"{PATH}/1/build")).status_code == 401


async def test_an_ordinary_account_sees_none_of_the_inside_and_changes_nothing(live):
    admin = await live.signed_in("boss", superuser=True)
    member = await live.signed_in("member")
    made = await admin.post(PATH, json=GOOD)
    assert made.status_code == 201, made.text[:300]
    profile_id = made.json()["id"]

    assert (await member.get(f"{PATH}/{profile_id}")).status_code == 403
    assert (await member.post(PATH, json=GOOD)).status_code == 403
    assert (await member.patch(f"{PATH}/{profile_id}", json={"description": "x"})).status_code == 403
    assert (await member.delete(f"{PATH}/{profile_id}")).status_code == 403
    assert (await member.post(f"{PATH}/{profile_id}/build")).status_code == 403
    assert (await member.get(PATH)).json() == []

    async with live.sessions() as db:
        row = (await db.execute(select(SandboxProfile))).scalar_one()
    assert (row.description, row.build_status) == ("adds a file", "none")


async def test_a_dockerfile_that_does_not_start_from_the_sandbox_is_refused(live):
    admin = await live.signed_in("boss", superuser=True)

    for dockerfile in ("FROM ubuntu:24.04\n", f"RUN true\nFROM {BASE}\n", ""):
        answered = await admin.post(PATH, json={**GOOD, "dockerfile": dockerfile})
        assert answered.status_code == 422, answered.text[:300]

    for bad in ({"build_files": {"../x": "y"}}, {"environment": {"NEXUS_SECRET_KEY": "x"}}, {"cpu_millicores": 5}):
        assert (await admin.post(PATH, json={**GOOD, **bad})).status_code == 422
    assert (await admin.get(PATH)).json() == []


async def test_a_name_is_taken_once_and_free_again_after_a_delete(live):
    admin = await live.signed_in("boss", superuser=True)
    first = await admin.post(PATH, json=GOOD)
    assert first.status_code == 201

    assert (await admin.post(PATH, json=GOOD)).status_code == 409
    assert (await admin.delete(f"{PATH}/{first.json()['id']}")).status_code == 204
    assert (await admin.delete(f"{PATH}/{first.json()['id']}")).status_code == 404
    assert (await admin.post(PATH, json=GOOD)).status_code == 201


async def test_a_profile_that_is_not_built_cannot_be_the_default_and_a_change_to_it_resets_the_build(live, cleanup):
    admin = await live.signed_in("boss", superuser=True)
    profile_id = (await admin.post(PATH, json=GOOD)).json()["id"]

    assert (await admin.patch(f"{PATH}/{profile_id}", json={"is_default": True})).status_code == 422

    await admin.post(f"{PATH}/{profile_id}/build")
    done = await _built(admin, profile_id)
    assert done["build_status"] == "ready", done["build_log"]
    cleanup["images"].append(done["image_tag"])

    assert (await admin.patch(f"{PATH}/{profile_id}", json={"is_default": True})).json()["is_default"] is True
    changed = await admin.patch(f"{PATH}/{profile_id}", json={"build_files": {"hello.txt": "changed\n"}})
    assert changed.json()["build_status"] == "none"
    assert changed.json()["image_tag"] is None


async def test_a_build_makes_the_image_and_a_second_build_while_it_runs_is_refused(live, cleanup, gateway_daemon):
    admin = await live.signed_in("boss", superuser=True)
    member = await live.signed_in("member")
    profile_id = (await admin.post(PATH, json=GOOD)).json()["id"]

    started = await admin.post(f"{PATH}/{profile_id}/build")
    assert started.status_code == 202, started.text[:300]
    assert started.json()["build_status"] == "building"
    assert (await admin.post(f"{PATH}/{profile_id}/build")).status_code == 409
    assert (await admin.patch(f"{PATH}/{profile_id}", json={"dockerfile": f"FROM {BASE}\n"})).status_code == 409
    assert (await admin.delete(f"{PATH}/{profile_id}")).status_code == 409

    done = await _built(admin, profile_id)
    assert done["build_status"] == "ready", done["build_log"]
    assert done["image_tag"].startswith("nexus-sandbox-profile-with-hello:")
    assert done["probed_at"] is not None
    cleanup["images"].append(done["image_tag"])

    image = gateway_daemon.images.get(done["image_tag"])
    assert image.id == done["image_digest"]
    output = gateway_daemon.containers.run(done["image_tag"], ["cat", "/tmp/hello.txt"], remove=True)
    assert output == b"hello from the profile\n"

    listed = (await member.get(PATH)).json()
    assert [item["name"] for item in listed] == ["with-hello"]
    assert set(listed[0]) == {
        "id",
        "name",
        "description",
        "build_status",
        "is_default",
        "cpu_millicores",
        "memory_mib",
        "pids_limit",
    }


async def test_a_build_that_fails_says_why_and_leaves_no_image(live):
    admin = await live.signed_in("boss", superuser=True)
    failing = {**GOOD, "name": "fails", "dockerfile": f"FROM {BASE}\nRUN exit 3\n", "build_files": {}}
    profile_id = (await admin.post(PATH, json=failing)).json()["id"]

    await admin.post(f"{PATH}/{profile_id}/build")
    done = await _built(admin, profile_id)

    assert done["build_status"] == "failed"
    assert done["image_tag"] is None
    assert "exit 3" in done["build_log"] or "returned a non-zero code: 3" in done["build_log"]
    assert (await admin.patch(f"{PATH}/{profile_id}", json={"is_default": True})).status_code == 422


async def test_an_image_that_cannot_run_the_engine_is_not_ready(live, cleanup):
    admin = await live.signed_in("boss", superuser=True)
    broken = {
        **GOOD,
        "name": "no-engine",
        "dockerfile": (
            f"FROM {BASE}\n"
            "COPY hello.txt /tmp/hello.txt\n"
            "ENV PYTHONPATH=/nowhere\n"
            "RUN rm -rf /usr/local/lib/python3.12/site-packages/nexus\n"
        ),
    }
    profile_id = (await admin.post(PATH, json=broken)).json()["id"]

    await admin.post(f"{PATH}/{profile_id}/build")
    done = await _built(admin, profile_id)

    assert done["build_status"] in {"failed"}, done["build_log"]
    assert "cannot start" in done["build_log"] or "rm" in done["build_log"]


async def test_a_conversation_started_from_a_profile_runs_its_image_under_its_limits(live, cleanup, gateway_daemon):
    admin = await live.signed_in("boss", superuser=True)
    async with live.sessions() as db:
        db.add(
            ModelEndpoint(
                agent_kind="claude-code",
                name="placeholder",
                base_url="http://127.0.0.1:9",
                api_key_ciphertext=seal(MASTER, "not-a-real-key"),
                created_by=live.users["boss"],
                default_model="placeholder-model",
                is_default=True,
            )
        )
        await db.commit()
    profile_id = (await admin.post(PATH, json=GOOD)).json()["id"]
    await admin.post(f"{PATH}/{profile_id}/build")
    done = await _built(admin, profile_id)
    assert done["build_status"] == "ready", done["build_log"]
    cleanup["images"].append(done["image_tag"])

    not_built = await admin.post(
        "/api/conversations", json={"tags": {"acpserver": "claude-code"}, "sandbox_profile_id": profile_id + 99}
    )
    assert not_built.status_code == 404

    started = await admin.post(
        "/api/conversations", json={"tags": {"acpserver": "claude-code"}, "sandbox_profile_id": profile_id}, timeout=200
    )
    assert started.status_code == 201, started.text[:300]
    name = live.driver.container_name(started.json()["id"])
    cleanup["containers"].append(name)

    container = gateway_daemon.containers.get(name)
    assert container.attrs["Config"]["Image"] == done["image_tag"]
    assert container.attrs["HostConfig"]["Memory"] == 768 * 1024 * 1024
    assert container.attrs["HostConfig"]["PidsLimit"] == 256
    assert container.attrs["HostConfig"]["NanoCpus"] == 1_000_000_000
    assert "FROM_PROFILE=yes" in container.attrs["Config"]["Env"]
    async with live.sessions() as db:
        row = await db.get(Conversation, started.json()["id"])
    assert row is not None
    assert row.sandbox_profile_id == profile_id

    assert (await admin.delete(f"{PATH}/{profile_id}")).status_code == 409
