"""Building a profile's image on the local Docker daemon, and checking that it is a sandbox.

Every call blocks on the daemon, so a caller runs them in a worker thread. The image is named after
the profile and a hash of what it was built from, so the same inputs always give the same name, and
a build that is not ``FROM`` the platform's sandbox image is refused before it starts.
"""

import hashlib
import io
import tarfile
import time
from dataclasses import dataclass

import docker
from docker.errors import APIError, BuildError, DockerException
from e2b_dockerfile_utils import DockerfileSyntaxError, parse_dockerfile_ast
from requests.exceptions import RequestException, Timeout

from .exceptions import InvalidDockerfileError

LOG_LIMIT = 20_000
"""How much of a build's output is kept: the end, where the reason for a failure is."""

PROBE_COMMAND = ["python", "-c", "import nexus.agent_server.api"]
"""What a built image must be able to do to be a sandbox: start the engine."""

PROBE_TIMEOUT_SECONDS = 120
"""Budget for starting the probe and waiting for its exit. Forced cleanup uses the daemon's separate request timeout."""


def check_dockerfile(text: str, base_image: str) -> None:
    """Refuse a Dockerfile whose first instruction is not ``FROM`` the platform's sandbox image.

    Raises:
        InvalidDockerfileError: It is empty, starts from something else, or builds in more than one stage.
    """
    try:
        instructions = parse_dockerfile_ast(text).instructions
    except DockerfileSyntaxError as error:
        raise InvalidDockerfileError() from error
    if not instructions or instructions[0].name != "FROM":
        raise InvalidDockerfileError()

    first = instructions[0]
    if first.flags or first.args != [base_image] or any(instruction.name == "FROM" for instruction in instructions[1:]):
        raise InvalidDockerfileError()


def content_hash(dockerfile: str, files: dict[str, str]) -> str:
    """Twelve hex characters that change when anything the build reads changes."""
    digest = hashlib.sha256()
    for part in (dockerfile, *(piece for path in sorted(files) for piece in (path, files[path]))):
        data = part.encode()
        digest.update(len(data).to_bytes(8, "big") + data)

    return digest.hexdigest()[:12]


def image_tag(name: str, dockerfile: str, files: dict[str, str]) -> str:
    """``nexus-sandbox-profile-<name>:<hash>``, lower-cased as a repository name has to be."""
    return f"nexus-sandbox-profile-{name.lower()}:{content_hash(dockerfile, files)}"


def build_context(dockerfile: str, files: dict[str, str]) -> bytes:
    """The Dockerfile and the build files as the tar archive the daemon builds from."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as archive:
        for path, text in {"Dockerfile": dockerfile, **files}.items():
            data = text.encode()
            member = tarfile.TarInfo(path)
            member.size = len(data)
            member.mode = 0o644
            member.mtime = 0
            archive.addfile(member, io.BytesIO(data))

    return buffer.getvalue()


@dataclass(frozen=True)
class Built:
    """What a successful build and probe leave."""

    image_id: str
    log: str


class BuildFailedError(Exception):
    """The build or the probe failed; ``log`` is what to show the administrator."""

    def __init__(self, log: str) -> None:
        super().__init__("the image did not build")
        self.log = log


def _tail(text: str) -> str:
    return text[-LOG_LIMIT:]


def build(client: docker.DockerClient, tag: str, context: bytes) -> Built:
    """Build the image, then start it once to see that it can run the engine.

    Raises:
        BuildFailedError: The daemon refused a step, or the engine cannot start in the image.
    """
    lines: list[str] = []
    try:
        for chunk in client.api.build(
            fileobj=io.BytesIO(context), custom_context=True, tag=tag, rm=True, forcerm=True, decode=True, pull=False
        ):
            if "stream" in chunk:
                lines.append(str(chunk["stream"]))
            if "error" in chunk:
                lines.append(str(chunk["error"]))
                raise BuildFailedError(_tail("".join(lines)))
    except (BuildError, APIError, DockerException) as error:
        lines.append(str(error))
        raise BuildFailedError(_tail("".join(lines))) from error

    try:
        deadline = time.monotonic() + PROBE_TIMEOUT_SECONDS
        probe = client.containers.create(tag, PROBE_COMMAND, network_mode="none", mem_limit="1g")
        try:
            probe.start()
            remaining = deadline - time.monotonic()
            try:
                if remaining <= 0:
                    raise Timeout()
                result = probe.wait(timeout=remaining)
            except RequestException as error:
                # A timeout after response headers can arrive as a requests.ConnectionError.
                if isinstance(error, Timeout) or time.monotonic() >= deadline:
                    lines.append(f"the probe timed out after {PROBE_TIMEOUT_SECONDS} seconds")
                    raise BuildFailedError(_tail("".join(lines))) from error
                raise
            if result["StatusCode"] != 0:
                stderr = probe.logs(stdout=False, stderr=True, tail=100).decode(errors="replace")
                lines.append(f"the engine cannot start in this image (exit {result['StatusCode']}):\n{stderr}")
                raise BuildFailedError(_tail("".join(lines)))
        finally:
            try:
                probe.remove(force=True, v=True)
            except (DockerException, RequestException) as error:
                lines.append(f"\nthe daemon could not remove probe container {probe.id}: {error}")
                raise BuildFailedError(_tail("".join(lines))) from error
    except (DockerException, RequestException) as error:
        lines.append(f"the probe did not run: {error}")
        raise BuildFailedError(_tail("".join(lines))) from error

    return Built(image_id=str(client.images.get(tag).id), log=_tail("".join(lines)))
