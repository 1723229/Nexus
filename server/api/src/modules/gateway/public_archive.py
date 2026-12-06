"""Export public conversation history without the sandbox's launch state."""

import json
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

import anyio
import httpx
from nexus.sdk.conversation.persistence_const import EVENT_NAME_RE
from starlette.background import BackgroundTask
from starlette.responses import Response, StreamingResponse

from .public_events import public_event


def project_archive(source, destination, conversation_id: str) -> None:
    folder = conversation_id.replace("-", "")
    with ZipFile(source) as incoming, ZipFile(destination, "w", ZIP_DEFLATED) as exported:
        exported.writestr(f"{folder}/", b"")
        for entry in incoming.infolist():
            parts = PurePosixPath(entry.filename).parts
            if not parts or parts[0] != folder or entry.is_dir():
                continue
            if len(parts) == 3 and parts[1] == "events" and EVENT_NAME_RE.fullmatch(parts[2]):
                value = public_event(json.loads(incoming.read(entry)))
            elif len(parts) == 2 and parts[1] in {"meta.json", "base_state.json"}:
                stored = json.loads(incoming.read(entry))
                value = {
                    key: stored[key]
                    for key in ("id", "title", "created_at", "execution_status", "leaf_event_id")
                    if key in stored
                }
            else:
                continue
            exported.writestr(entry.filename, json.dumps(value, ensure_ascii=False).encode())
    destination.seek(0)


async def public_archive(upstream: httpx.Response, conversation_id: str) -> Response:
    output = TemporaryFile()
    try:
        with TemporaryFile() as source:
            async with anyio.wrap_file(source) as sink:
                async for chunk in upstream.aiter_bytes():
                    await sink.write(chunk)
                await sink.seek(0)
                await anyio.to_thread.run_sync(project_archive, source, output, conversation_id)
    except (ValueError, BadZipFile, httpx.TransportError):
        output.close()
        return Response(status_code=502, content=b"The conversation history could not be exported.")
    except BaseException:
        output.close()
        raise
    finally:
        await upstream.aclose()

    async def chunks():
        async with anyio.wrap_file(output) as reader:
            while data := await reader.read(65536):
                yield data

    return StreamingResponse(
        chunks(),
        media_type="application/zip",
        background=BackgroundTask(output.close),
        headers={"Content-Disposition": f'attachment; filename="{conversation_id}.zip"'},
    )
