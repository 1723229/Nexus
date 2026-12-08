"""Running a conversation's container on the local Docker daemon.

Every call blocks on the daemon, so each one runs in a worker thread. A container is
named after its conversation, labelled with the deployment it belongs to and with the
conversation itself, and removes itself when it stops: what survives a stop is the
conversation's directories, which is all a rebuild needs.
"""

import asyncio
import hashlib
import json
import socket
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import docker
from docker.errors import DockerException, ImageNotFound, NotFound

from ...modules.sandbox.driver import RunnerInfo, SandboxImageMissing
from ...modules.sandbox.launch import LaunchSpec, RunningSandbox

LABEL_CONVERSATION = "nexus.conversation"
LABEL_DEPLOYMENT = "nexus.deployment"
"""The reconciler treats the containers carrying these as its own, and nothing else."""

ENGINE_PORT = 8000
"""Where the engine listens inside the container; the same number as ``LaunchSpec.host_port``."""

STOP_GRACE_SECONDS = 30
"""Long enough for the engine to flush a run to disk before the container goes."""

REMOVAL_WAIT_SECONDS = 15
"""The daemon removes a stopped container a moment after the stop returns."""

HOST_INFO_TTL_SECONDS = 30
MIB = 1024 * 1024


def _available_memory(total_bytes: int) -> int | None:
    try:
        fields = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())
        total = int(fields["MemTotal"].split()[0]) * 1024
        available = int(fields["MemAvailable"].split()[0]) // 1024
    except (OSError, ValueError, KeyError):
        return None
    # A Docker socket can belong to a different kernel, for example under Docker Desktop.
    return available if abs(total - total_bytes) <= total_bytes // 20 else None


def _free_loopback_port() -> int:
    """A port the API publishes the container on, bound to this host only."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))

        return int(probe.getsockname()[1])


class DockerSandboxDriver:
    """The phase 1 driver: one container per conversation, on the API's own daemon."""

    def __init__(
        self,
        deployment: str = "local",
        client: docker.DockerClient | None = None,
        *,
        network: str | None = None,
    ) -> None:
        self._deployment = deployment
        self._client = client
        self._network = network
        self._ports: dict[str, int] = {}
        self._scan_lock = asyncio.Lock()
        self._scan_key: tuple | None = None
        self._scan_result: dict[str, dict] = {}
        self._info_lock = asyncio.Lock()
        self._inventory: RunnerInfo | None = None
        self._inventory_expires = 0.0

    def _exposure(self, port: int) -> dict[str, Any]:
        """How the container is reached: on a shared network by name, or on a loopback port of this host."""
        if self._network:
            return {"network": self._network}

        return {"ports": {f"{ENGINE_PORT}/tcp": ("127.0.0.1", port)}}

    def _address(self, container_name: str, port: int) -> str:
        if self._network:
            return f"http://{container_name}:{ENGINE_PORT}"

        return f"http://127.0.0.1:{port}"

    def _docker(self) -> docker.DockerClient:
        if self._client is None:
            self._client = docker.from_env()

        return self._client

    def _scan_adapters(self, image: str, specs: dict[str, tuple], refresh: bool) -> dict[str, dict]:
        docker_client = self._docker()
        image_id = docker_client.images.get(image).id
        cache_key = (image_id, tuple(sorted(specs.items())))
        if not refresh and self._scan_key == cache_key:
            return self._scan_result
        script = Path(__file__).with_name("inspect_adapters.py").read_text(encoding="utf-8")
        container = docker_client.containers.run(
            image_id,
            entrypoint=["python", "-I", "-c", script],
            command=[json.dumps(specs)],
            user="10001:10001",
            detach=True,
            read_only=True,
            network_disabled=True,
            cap_drop=["ALL"],
            security_opt=["no-new-privileges"],
            pids_limit=24,
            mem_limit="96m",
            nano_cpus=500_000_000,
        )
        try:
            if container.wait(timeout=15)["StatusCode"] != 0:
                raise RuntimeError("The sandbox image inventory failed.")
            raw = container.logs(stdout=True, stderr=False, tail=1)
            items = json.loads(raw)
            checked = datetime.now(UTC).isoformat()
            result = {name: {**items[name], "image_digest": image_id, "scanned_at": checked} for name in specs}
        finally:
            container.remove(force=True)
        self._scan_key, self._scan_result = cache_key, result
        return result

    async def scan_adapters(self, image: str, specs: dict[str, tuple], *, refresh: bool = False) -> dict[str, dict]:
        async with self._scan_lock:
            return await asyncio.to_thread(self._scan_adapters, image, specs, refresh)

    def container_name(self, conversation_id: str) -> str:
        """A DNS-safe name unique to this deployment and conversation."""
        identity = f"{self._deployment}\0{conversation_id}".encode()
        return f"nexus-sandbox-{hashlib.sha256(identity).hexdigest()[:32]}"

    def _find(self, conversation_id: str) -> docker.models.containers.Container | None:
        for name in (self.container_name(conversation_id), f"nexus-sandbox-{conversation_id}"):
            try:
                found = self._docker().containers.get(name)
            except NotFound:
                continue
            labels = found.labels
            if labels.get(LABEL_DEPLOYMENT) == self._deployment and labels.get(LABEL_CONVERSATION) == conversation_id:
                return found
        return None

    def _start(self, spec: LaunchSpec) -> RunningSandbox:
        client = self._docker()
        port = 0 if self._network else (self._ports.get(spec.conversation_id) or _free_loopback_port())
        self._ports[spec.conversation_id] = port

        existing = self._find(spec.conversation_id)
        if existing is None:
            try:
                if spec.image.startswith("sha256:"):
                    # A pinned local image ID cannot be fetched by repository name.
                    client.images.get(spec.image)
                container = client.containers.run(
                    image=spec.image,
                    name=self.container_name(spec.conversation_id),
                    detach=True,
                    auto_remove=True,
                    init=True,
                    cap_drop=["ALL"],
                    security_opt=["no-new-privileges"],
                    mem_limit=f"{spec.memory_mib}m",
                    nano_cpus=spec.cpu_millicores * 1_000_000,
                    pids_limit=spec.pids_limit,
                    user="10001:10001",
                    working_dir="/workspace",
                    environment=spec.environment,
                    volumes={
                        mount.source: {"bind": mount.target, "mode": "ro" if mount.read_only else "rw"} for mount in spec.mounts
                    },
                    **self._exposure(port),
                    labels={
                        **spec.labels,
                        LABEL_CONVERSATION: spec.conversation_id,
                        LABEL_DEPLOYMENT: self._deployment,
                    },
                )
            except ImageNotFound as missing:
                raise SandboxImageMissing(f"the sandbox image {spec.image!r} is not built on this host") from missing
        else:
            container = existing
            if container.status != "running":
                container.start()

        container.reload()
        # A previous API worker may have published a different ephemeral port.
        endpoint = (
            self._address(str(container.name), port)
            if existing is None or self._network
            else self._endpoint_of(spec.conversation_id)
        )
        if endpoint is None:
            raise RuntimeError("The existing sandbox has no published endpoint")
        return RunningSandbox(
            container_id=str(container.id),
            endpoint=endpoint,
            image_digest=(container.image.id if container.image is not None else None),
        )

    async def launch(self, spec: LaunchSpec) -> RunningSandbox:
        """Start the conversation's container, or answer the address one already has."""
        return await asyncio.to_thread(self._start, spec)

    def _stop(self, conversation_id: str) -> None:
        container = self._find(conversation_id)
        if container is None:
            self._ports.pop(conversation_id, None)
            return

        try:
            container.stop(timeout=STOP_GRACE_SECONDS)
        except NotFound:
            pass
        finally:
            self._ports.pop(conversation_id, None)

        self._wait_removed(conversation_id)

    def _wait_removed(self, conversation_id: str) -> None:
        """Return once the container is gone, so a relaunch never finds it half removed."""
        deadline = time.monotonic() + REMOVAL_WAIT_SECONDS
        while self._find(conversation_id) is not None:
            if time.monotonic() > deadline:
                raise RuntimeError(f"the sandbox container of {conversation_id} was stopped but is still not removed")
            time.sleep(0.1)

    async def stop(self, conversation_id: str) -> None:
        """Stop the container; it removes itself, so the next launch rebuilds it."""
        await asyncio.to_thread(self._stop, conversation_id)

    def _endpoint_of(self, conversation_id: str) -> str | None:
        container = self._find(conversation_id)
        if container is None or container.status != "running":
            return None

        container.reload()
        if self._network:
            return self._address(str(container.name), 0)

        published = (container.attrs.get("NetworkSettings") or {}).get("Ports") or {}
        for bindings in published.values():
            for binding in bindings or []:
                if binding.get("HostIp") in ("127.0.0.1", "::1", "0.0.0.0", ""):
                    return f"http://127.0.0.1:{binding['HostPort']}"

        return None

    async def endpoint_of(self, conversation_id: str) -> str | None:
        return await asyncio.to_thread(self._endpoint_of, conversation_id)

    async def share_stopped_history(self, conversation_id: str, root: Path, image: str) -> None:
        """Make old owner-only events readable, without launching the conversation's engine."""

        def share() -> None:
            if self._find(conversation_id) is not None or root.is_symlink() or not root.is_dir():
                raise RuntimeError("The stopped conversation's event directory is not available for repair.")
            self._docker().containers.run(
                image,
                entrypoint=["python"],
                command=["/usr/local/lib/nexus/share-event-history.py", "/session", conversation_id],
                user="10001:10001",
                mounts=[docker.types.Mount(target="/session", source=str(root), type="bind")],
                network_mode="none",
                read_only=True,
                cap_drop=["ALL"],
                security_opt=["no-new-privileges"],
                mem_limit="128m",
                pids_limit=32,
                remove=True,
            )

        task = asyncio.create_task(asyncio.to_thread(share))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            # The caller holds the restore lock until the helper has exited.
            with suppress(DockerException, OSError, RuntimeError):
                await task
            raise
        except (DockerException, OSError) as error:
            raise RuntimeError("Saved history could not be shared.") from error

    def _conversations(self) -> list[str]:
        # The daemon includes labels in its snapshot. A later inspect can race with auto-removal.
        found = self._docker().api.containers(all=True, filters={"label": f"{LABEL_DEPLOYMENT}={self._deployment}"})

        return sorted(str(row["Labels"][LABEL_CONVERSATION]) for row in found if LABEL_CONVERSATION in row["Labels"])

    async def conversations(self) -> list[str]:
        """The conversations that have a container of this deployment on the daemon, running or not."""
        return await asyncio.to_thread(self._conversations)

    def _host_info(self) -> RunnerInfo:
        daemon = self._docker().api
        stats = daemon.info()
        total_bytes = int(stats["MemTotal"])
        available_bytes = stats.get("MemAvailable")
        available = int(available_bytes) // MIB if available_bytes is not None else _available_memory(total_bytes)
        running = daemon.containers(filters={"label": [f"{LABEL_DEPLOYMENT}={self._deployment}", LABEL_CONVERSATION]})
        return RunnerInfo(int(stats["NCPU"]) * 1000, total_bytes // MIB, available, len(running))

    async def info(self) -> RunnerInfo:
        async with self._info_lock:
            if self._inventory is None or time.monotonic() >= self._inventory_expires:
                self._inventory = await asyncio.to_thread(self._host_info)
                self._inventory_expires = time.monotonic() + HOST_INFO_TTL_SECONDS
            return self._inventory


def clear_directory(directory: str, image: str) -> None:
    """Empty a directory the sandbox user filled, by running as root in a throwaway container.

    The sandbox runs as another user than the API, and what it creates there it owns, so the API's own
    removal is refused for any directory the sandbox made. The container only sees that one directory.
    """
    docker.from_env().containers.run(
        image,
        entrypoint=["find"],
        command=["/target", "-mindepth", "1", "-delete"],
        user="0:0",
        volumes={directory: {"bind": "/target", "mode": "rw"}},
        remove=True,
    )


def unavailable() -> str | None:
    """Why the daemon cannot be used, or ``None`` when it can."""
    try:
        docker.from_env().ping()
    except (DockerException, OSError) as error:
        return str(error)

    return None
