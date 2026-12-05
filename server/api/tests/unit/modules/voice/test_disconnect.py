"""A disconnect after upload must release the pending voice request and its recording."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from starlette.types import Message

from src.modules.voice import routes


@pytest.mark.parametrize("operation", ["speech", "transcriptions"])
async def test_disconnect_after_body_cancels_provider(operation):
    started, stopped = asyncio.Event(), asyncio.Event()
    files = []

    async def upstream(source, **kwargs):
        if operation == "transcriptions":
            files.append(source)
        started.set()
        try:
            await asyncio.Future()
        finally:
            stopped.set()

    service = SimpleNamespace(
        settings=SimpleNamespace(asr_configured=True, asr_max_bytes=1024),
        transcribe=upstream,
        synthesize=upstream,
    )
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.get_current_principal] = lambda: object()
    app.dependency_overrides[routes.voice_service] = lambda: service
    path = "/api/voice/" + operation
    data = {"json": {"text": "read"}} if operation == "speech" else {"files": {"file": ("clip.wav", b"audio")}}
    request = httpx.Request("POST", "http://test" + path, **data)
    incoming: asyncio.Queue[Message] = asyncio.Queue()
    await incoming.put({"type": "http.request", "body": request.read(), "more_body": False})
    scope = {
        "type": "http",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "query_string": b"",
        "headers": [(k.lower(), v) for k, v in request.headers.raw],
    }

    async def send(event):
        pass

    task = asyncio.create_task(app(scope, incoming.get, send))
    try:
        await asyncio.wait_for(started.wait(), 2)
        await incoming.put({"type": "http.disconnect"})
        await asyncio.wait_for(stopped.wait(), 1)
        await asyncio.wait_for(task, 1)
        assert all(file.closed for file in files)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
