from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from pathlib import PurePath

import httpx
from starlette.datastructures import UploadFile


def safe_filename(filename: str | None) -> str:
    value = PurePath(filename or "audio").name.replace('"', "_").strip()
    return value or "audio"


class UploadMultipartStream(httpx.AsyncByteStream):
    """Stream one uploaded file without buffering the whole audio in memory."""

    def __init__(
        self,
        upload: UploadFile,
        fields: dict[str, str],
        *,
        boundary: str | None = None,
        chunk_size: int = 1024 * 1024,
    ) -> None:
        self.upload = upload
        self.fields = fields
        self.boundary = boundary or f"----nexus-{secrets.token_hex(16)}"
        self.chunk_size = chunk_size

    def _field_header(self, name: str) -> bytes:
        return (
            f"--{self.boundary}\r\n"
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f"{self.fields[name]}\r\n"
        ).encode()

    def _file_header(self) -> bytes:
        filename = safe_filename(self.upload.filename)
        content_type = self.upload.content_type or "application/octet-stream"
        return (
            f"--{self.boundary}\r\n"
            f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for name in self.fields:
            yield self._field_header(name)
        yield self._file_header()
        while True:
            chunk = await self.upload.read(self.chunk_size)
            if not chunk:
                break
            yield chunk
        yield f"\r\n--{self.boundary}--\r\n".encode()

    def content_length(self) -> int | None:
        size = self.upload.size
        if size is None:
            return None
        length = sum(len(self._field_header(name)) for name in self.fields)
        return length + len(self._file_header()) + size + len(f"\r\n--{self.boundary}--\r\n".encode())

