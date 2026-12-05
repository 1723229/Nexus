"""What the sandbox's user leaves in a conversation's directories can be removed by the API's own user."""

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import docker
import pytest
from docker.errors import ImageNotFound

from src.infrastructure.sandbox.docker_driver import clear_directory, unavailable
from src.modules.conversation.launch import prepare, session_dirs

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
CONVERSATION = "6f1c2a9e-3b4d-4e5f-8a7b-9c0d1e2f3a4b"
API_UID = 999
SANDBOX_UID = 10001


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
def volume() -> Iterator[Path]:
    """A data volume the API's user can walk into, which a pytest temporary directory is not."""
    root = Path(tempfile.mkdtemp(prefix="nexus-owner-"))
    root.chmod(0o755)

    yield root

    shutil.rmtree(root, ignore_errors=True)


def _as_the_api_user(code: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    if os.geteuid() != 0:
        pytest.fail("this test needs to run as root, to drop to the API's user for the removal")

    interpreter = next(
        (path for path in ("/usr/bin/python3", "/usr/local/bin/python3") if os.access(path, os.X_OK)),
        None,
    )
    if interpreter is None:
        pytest.fail("this test needs a system python3 the API's user can run")

    return subprocess.run(
        [interpreter, "-c", code, *arguments],
        user=API_UID,
        group=API_UID,
        capture_output=True,
        text=True,
        check=False,
    )


def test_what_the_sandbox_user_leaves_behind_is_removable_by_another_user(daemon: docker.DockerClient, volume: Path):
    dirs = session_dirs(str(volume), CONVERSATION)
    prepare(dirs)
    for path in (volume, *volume.rglob("*")):
        os.chown(path, API_UID, API_UID)
    script = (
        f"cd {dirs.workspace} && mkdir -p src/deep && echo a > src/a.txt && echo b > src/deep/b.txt "
        "&& mkdir private && echo c > private/c.txt && chmod 700 private "
        "&& echo d > readonly.txt && chmod 444 readonly.txt "
        f"&& mkdir -p {dirs.home}/.cache/tool && echo e > {dirs.home}/.cache/tool/e.bin"
    )
    daemon.containers.run(
        IMAGE,
        entrypoint=["sh", "-c"],
        command=[script],
        user=f"{SANDBOX_UID}:{SANDBOX_UID}",
        volumes={
            str(dirs.state): {"bind": str(dirs.state), "mode": "rw"},
            str(dirs.workspace): {"bind": str(dirs.workspace), "mode": "rw"},
        },
        remove=True,
    )
    assert (dirs.workspace / "src" / "deep" / "b.txt").read_text().strip() == "b"
    assert os.stat(dirs.workspace / "src").st_uid == SANDBOX_UID

    refused = _as_the_api_user(
        "import shutil, sys; shutil.rmtree(sys.argv[1])",
        str(dirs.root),
    )
    assert refused.returncode != 0, "the API user could remove what the sandbox user made without help"
    assert "Permission denied" in refused.stderr

    clear_directory(str(dirs.root), IMAGE)

    removal = _as_the_api_user(
        "import shutil, sys; shutil.rmtree(sys.argv[1])",
        str(dirs.root),
    )

    assert removal.returncode == 0, removal.stderr[-600:]
    assert not dirs.root.exists()
