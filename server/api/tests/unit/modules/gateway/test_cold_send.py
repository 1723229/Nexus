"""A user write may wake its sandbox, but can only be submitted once."""

from contextlib import AsyncExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from crudauth import Principal
from starlette.requests import Request
from starlette.responses import Response

from src.modules.conversation.creation import Provisioning
from src.modules.conversation.exceptions import SandboxStartFailedError
from src.modules.gateway import routes
from src.modules.gateway.instance import Target
from src.modules.gateway.proxy import forward

WRITER = object()
TARGET = Target("http://engine", 5, 10)
PROVISIONING = Provisioning(image="test-sandbox", data_dir="/data", master_key="test", max_live=8, max_per_user=3)


@pytest.fixture
def gateway(monkeypatch):
    cid = str(uuid4())
    mocks = SimpleNamespace(
        get_driver=MagicMock(),
        local_session=MagicMock(),
        get_client=MagicMock(),
        pin_available=AsyncMock(return_value=True),
        authorize=AsyncMock(return_value=WRITER),
        acquire=AsyncMock(side_effect=[None, TARGET]),
        _unavailable=AsyncMock(return_value=Response(status_code=503)),
        provisioning=AsyncMock(return_value=PROVISIONING),
        ensure_runtime=AsyncMock(),
        forward=AsyncMock(return_value=Response(status_code=200)),
    )
    for name, mock in vars(mocks).items():
        monkeypatch.setattr(routes, name, mock)

    async def request(method="POST", path="events", body=b""):
        scope = {"type": "http", "method": method, "path": f"/api/conversations/{cid}/{path}", "headers": []}
        receive = AsyncMock(side_effect=[{"type": "http.request", "body": body, "more_body": False}])
        async with AsyncExitStack() as lifetime:
            return await routes.gateway_http(Request(scope, receive), Principal(user_id=12), lifetime)

    mocks.request = request
    return mocks


@pytest.mark.parametrize("path", ["events", "file/upload"])
async def test_cold_write_waits_for_recovery_then_forwards_once(gateway, path):
    async def restore(*args, **kwargs):
        gateway.forward.assert_not_awaited()

    gateway.ensure_runtime.side_effect = restore
    assert (await gateway.request(path=path)).status_code == 200
    gateway.provisioning.assert_awaited_once_with(gateway.local_session.return_value.__aenter__.return_value, 12)
    gateway.ensure_runtime.assert_awaited_once()
    assert gateway.ensure_runtime.await_args.kwargs["config"] is PROVISIONING
    gateway.forward.assert_awaited_once()
    assert gateway.forward.await_args.args[1] == TARGET.endpoint


async def test_warm_write_does_not_restore_or_replay_an_upstream_failure(gateway):
    gateway.acquire.side_effect = [TARGET]
    gateway.forward.return_value = Response(status_code=502)
    assert (await gateway.request()).status_code == 502
    gateway.provisioning.assert_not_awaited()
    gateway.ensure_runtime.assert_not_awaited()
    gateway.forward.assert_awaited_once()


async def test_failed_restore_does_not_forward(gateway):
    gateway.ensure_runtime.side_effect = SandboxStartFailedError()
    with pytest.raises(SandboxStartFailedError):
        await gateway.request()
    gateway.forward.assert_not_awaited()


async def test_denied_user_cannot_wake_sandbox(gateway):
    gateway.authorize.return_value = None
    assert (await gateway.request()).status_code == 404
    gateway.ensure_runtime.assert_not_awaited()
    gateway.forward.assert_not_awaited()
    gateway.acquire.assert_not_awaited()


async def test_access_revoked_while_starting_does_not_forward(gateway):
    gateway.authorize.side_effect = [WRITER, None]
    assert (await gateway.request()).status_code == 404
    gateway.ensure_runtime.assert_awaited_once()
    gateway.forward.assert_not_awaited()


async def test_history_read_does_not_wake_sandbox(gateway):
    assert (await gateway.request("GET", "events/count")).status_code == 503
    gateway.ensure_runtime.assert_not_awaited()
    gateway.forward.assert_not_awaited()


@pytest.mark.parametrize(
    ("method", "path", "failure", "consumed", "recover"),
    [
        ("POST", "events", httpx.ConnectError, False, True),
        ("POST", "file/upload", httpx.ConnectTimeout, False, True),
        ("POST", "events", httpx.ConnectError, True, False),
        ("POST", "events", httpx.ReadError, True, False),
        ("POST", "events", httpx.WriteTimeout, True, False),
        ("GET", "events/count", httpx.ConnectError, False, False),
    ],
)
async def test_stale_running_address_only_retries_a_definitely_unsent_write(
    gateway, monkeypatch, method, path, failure, consumed, recover
):
    first = Target("http://old-engine", 4, 9)
    gateway.acquire.side_effect = [first, TARGET]
    deliveries = []
    hosts = []

    class Engine(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            hosts.append(request.url.host)
            if request.url.host == "old-engine":
                if consumed:
                    deliveries.append(await request.aread())
                raise failure("connection lost", request=request)
            deliveries.append(await request.aread())
            return httpx.Response(200)

    async with httpx.AsyncClient(transport=Engine()) as client:
        gateway.get_client.return_value = client
        monkeypatch.setattr(routes, "forward", forward)
        answer = await gateway.request(method, path, body=b"original payload")

    assert answer.status_code == (200 if recover else 502)
    assert gateway.ensure_runtime.await_count == int(recover)
    assert hosts == (["old-engine", "engine"] if recover else ["old-engine"])
    assert deliveries == ([b"original payload"] if consumed or recover else [])
