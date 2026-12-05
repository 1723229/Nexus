"""Forwarding one HTTP request to a conversation's engine, streamed in both directions.

The body goes out as it arrives and the engine's answer comes back as it is produced, so a long
run that streams events is not held in memory. The caller's credentials never leave this module
with the request: the headers are rebuilt with the conversation's own session key. An engine that
cannot be reached answers 502, which is the one thing the caller learns about it.
"""

from collections.abc import AsyncIterator

import httpx
from starlette.background import BackgroundTask
from starlette.requests import Request
from starlette.responses import Response, StreamingResponse

from .headers import forwarded_to_engine, returned_to_caller

CONNECT_TIMEOUT_SECONDS = 5.0

TIMEOUT = httpx.Timeout(connect=CONNECT_TIMEOUT_SECONDS, read=None, write=None, pool=None)
"""Only the connection has a limit: a run can stay silent for as long as the agent thinks."""


def new_client() -> httpx.AsyncClient:
    """A client for forwarding, shared by every request of one worker."""
    return httpx.AsyncClient(timeout=TIMEOUT, follow_redirects=False)


class SandboxNotConnected(Response):
    """The engine connection failed before httpx requested any of the incoming body."""


async def forward(request: Request, endpoint: str, path: str, session_key: str, client: httpx.AsyncClient) -> Response:
    """Send the request to the engine at ``endpoint`` under ``path`` and stream its answer back."""
    url = httpx.URL(endpoint).copy_with(path=path, query=request.url.query.encode())
    started_body = False

    async def body() -> AsyncIterator[bytes]:
        nonlocal started_body
        started_body = True
        async for chunk in request.stream():
            yield chunk

    outgoing = client.build_request(
        request.method,
        url,
        headers=forwarded_to_engine(
            [(name.decode("latin-1"), value.decode("latin-1")) for name, value in request.headers.raw], session_key
        ),
        content=body(),
    )

    try:
        upstream = await client.send(outgoing, stream=True)
    except httpx.TransportError as error:
        response_type = (
            SandboxNotConnected
            if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)) and not started_body
            else Response
        )
        return response_type(status_code=502, content=b"The conversation's sandbox did not answer.")

    response = StreamingResponse(
        upstream.aiter_raw(), status_code=upstream.status_code, background=BackgroundTask(upstream.aclose)
    )
    response.raw_headers = [
        (name.lower().encode("latin-1"), value.encode("latin-1"))
        for name, value in returned_to_caller(upstream.headers.multi_items())
    ]

    return response
