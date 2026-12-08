"""What the sandbox's user leaves in a conversation's directories can be removed by the API's own user."""

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import docker
import pytest
from docker.errors import ImageNotFound

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, clear_directory, unavailable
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


def _as_the_api_user_in_the_sandbox_group(code: str, *arguments: str) -> subprocess.CompletedProcess[str]:
    """Run as the API's user with the sandbox user's group as a supplementary one, as the API's container is."""
    interpreter = next(path for path in ("/usr/bin/python3", "/usr/local/bin/python3") if os.access(path, os.X_OK))

    return subprocess.run(
        [interpreter, "-c", code, *arguments],
        user=API_UID,
        group=API_UID,
        extra_groups=[SANDBOX_UID],
        capture_output=True,
        text=True,
        check=False,
    )


READ_EVENTS = "\n".join(
    [
        "import pathlib, sys",
        "names = sorted(path.name for path in pathlib.Path(sys.argv[1]).iterdir())",
        "for path in sorted(pathlib.Path(sys.argv[1]).glob('event-*.json')):",
        "    path.read_bytes()",
        "print(len(names))",
    ]
)


def _write_conversation_as_the_engine(daemon: docker.DockerClient, dirs, conversation: Path, *, with_metadata: bool) -> None:
    """The engine's own stores write a real conversation, in the image, as the sandbox user, the way it really runs."""
    code = "\n".join(
        [
            "from nexus.sdk.conversation.event_store import EventLog",
            "from nexus.sdk.event import MessageEvent",
            "from nexus.sdk.io import LocalFileStore",
            "from nexus.sdk.llm import Message, TextContent",
            f"store = LocalFileStore('{conversation}')",
            "store.write('meta.json', '{}')" if with_metadata else "pass",
            "log = EventLog(store)",
            "for i in range(3):",
            "    message = Message(role='user', content=[TextContent(text=f'm{i}')])",
            "    log.append(MessageEvent(source='user', llm_message=message))",
        ]
    )
    daemon.containers.run(
        IMAGE,
        command=["python", "-c", code],
        user=f"{SANDBOX_UID}:{SANDBOX_UID}",
        volumes={str(dirs.state): {"bind": str(dirs.state), "mode": "rw"}},
        remove=True,
    )


def _prepared(volume: Path):
    dirs = session_dirs(str(volume), CONVERSATION)
    prepare(dirs)
    for path in (volume, *volume.rglob("*")):
        os.chown(path, API_UID, API_UID)

    return dirs, dirs.conversations / "6f1c2a9e3b4d4e5f8a7b9c0d1e2f3a4b"


def test_what_the_engine_writes_is_readable_by_the_api_through_the_sandbox_group(daemon: docker.DockerClient, volume: Path):
    """The API lists the events directory and reads every event file, with the sandbox group and not without it."""
    dirs, conversation = _prepared(volume)
    _write_conversation_as_the_engine(daemon, dirs, conversation, with_metadata=False)

    without_the_group = _as_the_api_user(READ_EVENTS, str(conversation / "events"))
    with_the_group = _as_the_api_user_in_the_sandbox_group(READ_EVENTS, str(conversation / "events"))

    assert without_the_group.returncode != 0, "the API read the engine's files without the sandbox group"
    assert with_the_group.returncode == 0, with_the_group.stderr[-600:]


def test_only_the_event_files_are_group_readable_and_the_rest_stays_owner_only(daemon: docker.DockerClient, volume: Path):
    dirs, conversation = _prepared(volume)
    _write_conversation_as_the_engine(daemon, dirs, conversation, with_metadata=True)

    events = sorted((conversation / "events").glob("event-*.json"))
    assert len(events) == 3
    assert {os.stat(path).st_mode & 0o777 for path in events} == {0o640}
    assert os.stat(conversation / "meta.json").st_mode & 0o777 == 0o600
    assert os.stat(conversation / "events").st_mode & 0o777 == 0o775

    read_meta = _as_the_api_user_in_the_sandbox_group(
        "print(open(__import__('sys').argv[1]).read())", str(conversation / "meta.json")
    )
    assert read_meta.returncode != 0, "the API read a file the engine keeps owner-only"


def test_the_upgrade_shares_old_events_without_sharing_private_state(daemon: docker.DockerClient, volume: Path):
    dirs, conversation = _prepared(volume)
    _write_conversation_as_the_engine(daemon, dirs, conversation, with_metadata=True)
    events = conversation / "events"
    for event in events.glob("event-*.json"):
        event.chmod(0o600)
    private = conversation / "meta.json"
    (events / "event-00003-aaaaaaaa.json").symlink_to(private)
    os.link(private, events / "event-00004-bbbbbbbb.json")
    assert _as_the_api_user_in_the_sandbox_group(READ_EVENTS, str(events)).returncode != 0
    script = Path(__file__).resolve().parents[5] / "deploy" / "script" / "share-event-history.py"

    def upgrade() -> bytes:
        output: bytes = daemon.containers.run(
            IMAGE,
            command=["python", "/share-events.py", "/sessions"],
            user=f"{SANDBOX_UID}:{SANDBOX_UID}",
            network_disabled=True,
            cap_drop=["ALL"],
            volumes={
                str(script): {"bind": "/share-events.py", "mode": "ro"},
                str(dirs.root.parent): {"bind": "/sessions", "mode": "rw"},
            },
            remove=True,
        )
        return output

    assert b"Shared 3 saved event files" in upgrade()
    assert b"Shared 0 saved event files" in upgrade()
    assert {path.stat().st_mode & 0o777 for path in events.glob("event-0000[0-2]-*.json")} == {0o640}
    assert private.stat().st_mode & 0o777 == 0o600


async def test_offline_helper_repairs_only_the_requested_conversation(daemon, volume):
    dirs, conversation = _prepared(volume)
    unrelated = dirs.conversations / uuid4().hex
    for target in (conversation, unrelated):
        _write_conversation_as_the_engine(daemon, dirs, target, with_metadata=True)
        for event in (target / "events").glob("event-*.json"):
            event.chmod(0o600)
    private = conversation / "meta.json"
    events = conversation / "events"
    (events / "event-00003-aaaaaaaa.json").symlink_to(private)
    os.link(private, events / "event-00004-bbbbbbbb.json")
    driver = DockerSandboxDriver(deployment=f"history-repair-{uuid4().hex}", client=daemon)

    await driver.share_stopped_history(CONVERSATION, dirs.root, IMAGE)
    await driver.share_stopped_history(CONVERSATION, dirs.root, IMAGE)

    assert {p.stat().st_mode & 0o777 for p in events.glob("event-0000[0-2]-*.json")} == {0o640}
    assert {p.stat().st_mode & 0o777 for p in (unrelated / "events").glob("event-*.json")} == {0o600}
    assert private.stat().st_mode & 0o777 == 0o600
    assert await driver.conversations() == []
