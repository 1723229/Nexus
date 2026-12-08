"""Fixtures for the gateway end to end: real Postgres, real uvicorn workers, a real engine container."""

import asyncio
import os
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path

import docker
import httpx
import pytest
import pytest_asyncio
from docker.errors import ImageNotFound, NotFound
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from src.infrastructure.sandbox.docker_driver import DockerSandboxDriver, unavailable
from src.modules.conversation.models import Conversation
from src.modules.gateway.keys import session_key
from src.modules.sandbox.launch import LaunchSpec, Mount
from src.modules.sandbox.models import SandboxInstance
from src.modules.user.models import User
from tests.model_routing import seed_selection

BACKEND = Path(__file__).resolve().parents[3]
IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")
SECRET = "gateway-e2e-secret-key-of-at-least-32-bytes"
PASSWORD = "Gateway-e2e-1!"
START_TIMEOUT_SECONDS = 90


@dataclass
class Live:
    """A running stack: the API on ``base``, one engine behind it, and the rows that tie them together."""

    base: str
    ws: str
    conversation_id: str
    endpoint: str
    driver: DockerSandboxDriver
    sessions: async_sessionmaker[AsyncSession]
    users: dict[str, int] = field(default_factory=dict)
    clients: list[httpx.AsyncClient] = field(default_factory=list)
    pid: int = 0

    async def signed_in(self, name: str, *, superuser: bool = False) -> httpx.AsyncClient:
        """Register the account through the API and sign it in, as a browser would.

        ``superuser`` sets the flag on the row after registering and before signing in, since the API
        never lets a signup carry it.
        """
        client = httpx.AsyncClient(base_url=self.base, timeout=30)
        self.clients.append(client)
        body = {"name": name.title(), "username": name, "email": f"{name}@example.com", "password": PASSWORD}
        made = await client.post("/api/v1/users/", json=body)
        assert made.status_code == 201, made.text[:300]
        if superuser:
            async with self.sessions() as db:
                await db.execute(update(User).where(User.username == name).values(is_superuser=True))
                await db.commit()
        login = await client.post("/api/v1/auth/login", data={"username": name, "password": PASSWORD})
        assert login.status_code == 200, login.text[:300]
        client.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        async with self.sessions() as db:
            self.users[name] = int((await db.execute(select(User.id).where(User.username == name))).scalar_one())

        return client

    async def open_conversation(self, owner: str, project: int | None = None) -> None:
        """The rows the API will write once it creates conversations: one conversation, one running container."""
        async with self.sessions() as db:
            selection = await seed_selection(db, self.users[owner], SECRET)
            db.add(
                Conversation(
                    id=self.conversation_id,
                    owner_id=self.users[owner],
                    project_id=project,
                    execution_snapshot=selection.snapshot(),
                )
            )
            await db.commit()
            db.add(
                SandboxInstance(conversation_id=self.conversation_id, state="running", endpoint=self.endpoint, key_generation=0)
            )
            await db.commit()

    @staticmethod
    def cookie(client: httpx.AsyncClient) -> dict[str, str]:
        return {"Cookie": "; ".join(f"{c.name}={c.value}" for c in client.cookies.jar)}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))

        return int(probe.getsockname()[1])


def _writable_dir(path: Path) -> Path:
    path.mkdir(parents=True)
    path.chmod(0o777)

    return path


@pytest.fixture(scope="module")
def gateway_daemon() -> docker.DockerClient:
    reason = unavailable()
    if reason is not None:
        pytest.fail(f"the Docker daemon cannot be used: {reason}")

    client = docker.from_env()
    try:
        client.images.get(IMAGE)
    except ImageNotFound:
        pytest.fail(f"{IMAGE} is not built on this host; run sandbox/build.sh from the repository root")

    return client


async def _start_engine(driver: DockerSandboxDriver, tmp_path: Path, conversation_id: str) -> str:
    """A real engine that accepts only the conversation's derived key, with the conversation created in it.

    Its directories are where the API keeps a conversation's, under the data volume the API is started with, so
    what the engine writes is what the API reads when it answers a conversation's history without the engine.
    """
    session = tmp_path / "data" / "sessions" / conversation_id
    state = _writable_dir(session / "state")
    workspace = _writable_dir(session / "workspace")
    key = session_key(SECRET, conversation_id, 0)
    spec = LaunchSpec(
        conversation_id=conversation_id,
        image=IMAGE,
        environment={
            "NEXUS_SESSION_API_KEYS_0": key,
            "NEXUS_SECRET_KEY": "gateway-e2e-engine-secret-key",
            "NEXUS_CONVERSATIONS_PATH": str(_writable_dir(state / "conversations")),
            "NEXUS_PERSISTENCE_DIR": str(_writable_dir(state / "persistence")),
            "HOME": str(_writable_dir(state / "home")),
        },
        mounts=(Mount(source=str(state), target=str(state)), Mount(source=str(workspace), target="/workspace")),
        labels={"nexus.test": "gateway-e2e"},
    )
    running = await driver.launch(spec)
    async with httpx.AsyncClient(base_url=running.endpoint, headers={"x-session-api-key": key}, timeout=30) as http:
        for _ in range(START_TIMEOUT_SECONDS):
            try:
                if (await http.get("/alive")).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)
        else:
            pytest.fail(f"the engine did not answer /alive within {START_TIMEOUT_SECONDS} seconds")

        created = await http.post(
            "/api/conversations",
            json={
                "conversation_id": conversation_id,
                "workspace": {"working_dir": "/workspace"},
                "agent_settings": {"agent_kind": "acp", "acp_server": "claude-code", "acp_model": "none"},
                "secrets": {
                    "ANTHROPIC_API_KEY": {"kind": "StaticSecret", "value": "not-a-real-key"},
                    "ANTHROPIC_BASE_URL": {"kind": "StaticSecret", "value": "http://127.0.0.1:9"},
                },
            },
        )
        assert created.status_code == 201, created.text[:500]

    return running.endpoint


async def _wait_ready(process: subprocess.Popen[bytes], base: str, log: Path) -> None:
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    async with httpx.AsyncClient(timeout=3) as http:
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(f"the API exited with {process.returncode}:\n{log.read_text()[-3000:]}")
            try:
                if (await http.get(f"{base}/health")).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)

    pytest.fail(f"the API did not answer /health within {START_TIMEOUT_SECONDS} seconds:\n{log.read_text()[-3000:]}")


@pytest_asyncio.fixture
async def live(
    gateway_daemon: docker.DockerClient, test_db_engine: AsyncEngine, test_db_url: str, tmp_path: Path
) -> AsyncIterator[Live]:
    conversation_id = str(uuid.uuid4())
    port = _free_port()
    deployment = f"gateway-e2e-{conversation_id}"
    log = tmp_path / "server.log"
    environment = {
        **os.environ,
        "PYTHONPATH": str(BACKEND),
        "DATABASE_URL": test_db_url,
        "SECRET_KEY": SECRET,
        "ENVIRONMENT": "local",
        "SESSION_BACKEND": "database",
        "RATE_LIMITER_BACKEND": "database",
        "SESSION_SECURE_COOKIES": "false",
        "CREATE_TABLES_ON_STARTUP": "false",
        "CACHE_ENABLED": "false",
        "CLIENT_CACHE_ENABLED": "false",
        "ADMIN_ENABLED": "false",
        "SANDBOX_DATA_DIR": str(tmp_path / "data"),
        "SANDBOX_IMAGE": IMAGE,
        "SANDBOX_DEPLOYMENT": deployment,
    }
    command = [
        sys.executable,
        "-m",
        "uvicorn",
        "src.interfaces.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--workers",
        "2",
    ]
    with log.open("wb") as sink:
        process = subprocess.Popen(command, cwd=BACKEND, env=environment, stdout=sink, stderr=subprocess.STDOUT)
        try:
            driver = DockerSandboxDriver(deployment=deployment, client=gateway_daemon)
            endpoint = await _start_engine(driver, tmp_path, conversation_id)
            base = f"http://127.0.0.1:{port}"
            await _wait_ready(process, base, log)
            stack = Live(
                base=base,
                ws=f"ws://127.0.0.1:{port}",
                conversation_id=conversation_id,
                endpoint=endpoint,
                driver=driver,
                sessions=async_sessionmaker(test_db_engine, class_=AsyncSession, expire_on_commit=False),
                pid=process.pid,
            )

            yield stack

            for client in stack.clients:
                await client.aclose()
        finally:
            process.terminate()
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
            for container in gateway_daemon.containers.list(all=True, filters={"label": f"nexus.deployment={deployment}"}):
                try:
                    container.remove(force=True)
                except NotFound:
                    pass
