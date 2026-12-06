"""Read and validate a skill package without writing to the filesystem."""

import asyncio
import base64
import hashlib
import io
import json
import stat
import zipfile
from pathlib import PurePosixPath
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx2
from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from ..common.schemas import EncodableText
from ..mcp.guarded_client import guarded_client
from .files import clean_path, sha256_hex
from .models import MAX_FILE_BYTES, MAX_VERSION_BYTES
from .schemas import FILES_MAX, Name, Scope, SkillFileIn, SkillFileRead

PACKAGE_LIMIT = MAX_VERSION_BYTES + 256 * 1024
ALLOWED_HOSTS = {"raw.githubusercontent.com", "codeload.github.com"}


class PackageSource(EncodableText):
    files: Annotated[list[SkillFileIn] | None, Field(max_length=FILES_MAX + 1)] = None
    zip_base64: Annotated[str | None, Field(max_length=4 * ((PACKAGE_LIMIT + 2) // 3), repr=False)] = None
    url: Annotated[str | None, Field(max_length=2048)] = None

    @model_validator(mode="after")
    def one_source(self) -> "PackageSource":
        if sum(v is not None for v in (self.files, self.zip_base64, self.url)) != 1:
            raise ValueError("Select a directory, ZIP file or allowed source URL.")
        return self


class PackageCreate(PackageSource):
    digest: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
    name: Name
    scope: Scope = "user"


class PackagePreview(BaseModel):
    name: str
    digest: str
    content: str
    files: list[SkillFileRead]
    source: Literal["directory", "zip", "url"]


async def _fetch(url: str) -> bytes:
    try:
        address = urlsplit(url)
    except ValueError as exc:
        raise HTTPException(422, "Invalid source URL.") from exc
    if address.scheme != "https" or address.netloc not in ALLOWED_HOSTS or address.query or address.fragment:
        raise HTTPException(422, "Choose an HTTPS source on raw.githubusercontent.com or codeload.github.com.")
    try:
        async with asyncio.timeout(20), guarded_client() as client, client.stream("GET", url) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                if len(data) + len(chunk) > PACKAGE_LIMIT:
                    raise HTTPException(422, "Package exceeds the size limit.")
                data.extend(chunk)
            return bytes(data)
    except (httpx2.HTTPError, TimeoutError) as exc:
        raise HTTPException(422, "The source could not be downloaded.") from exc


def _unzip(data: bytes) -> list[tuple[str, int, bytes]]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            result: list[tuple[str, int, bytes]] = []
            total = 0
            for entry in archive.infolist():
                clean_path(entry.filename.rstrip("/"))
                kind = stat.S_IFMT(entry.external_attr >> 16)
                if kind not in (0, stat.S_IFREG, stat.S_IFDIR) or entry.flag_bits & 1:
                    raise ValueError
                if entry.is_dir():
                    continue
                total += entry.file_size
                if entry.file_size > MAX_FILE_BYTES or total > MAX_VERSION_BYTES or len(result) >= FILES_MAX + 1:
                    raise ValueError
                result.append((entry.filename, (entry.external_attr >> 16) & 0o777 or 0o644, archive.read(entry)))
            return result
    except (ValueError, RuntimeError, NotImplementedError, zipfile.BadZipFile, OSError) as exc:
        raise HTTPException(422, "Invalid ZIP file, unsupported entry or package limit exceeded.") from exc


async def unpack(source: PackageSource) -> tuple[PackagePreview, list[SkillFileIn]]:
    if source.files is not None:
        if sum(len(f.content_base64) for f in source.files) > 4 * ((MAX_VERSION_BYTES + 2) // 3 + len(source.files)):
            raise HTTPException(422, "Package exceeds the size limit.")
        entries = [(f.path, f.mode, f.data()) for f in source.files]
        kind = "directory"
    elif source.url is not None:
        data = await _fetch(source.url)
        entries = (
            [("SKILL.md", 0o644, data)]
            if urlsplit(source.url).path.endswith("/SKILL.md")
            else await asyncio.to_thread(_unzip, data)
        )
        kind = "url"
    else:
        try:
            data = base64.b64decode(source.zip_base64 or "", validate=True)
        except ValueError as exc:
            raise HTTPException(422, "Invalid ZIP encoding.") from exc
        entries = await asyncio.to_thread(_unzip, data)
        kind = "zip"
    paths = [clean_path(path) for path, _, _ in entries]
    folded = {path.casefold() for path in paths}
    if any(str(parent).casefold() in folded for path in paths for parent in PurePosixPath(path).parents):
        raise HTTPException(422, "A file and a directory share the same path.")
    manifests = [path for path in paths if PurePosixPath(path).name == "SKILL.md"]
    if len(manifests) != 1 or len({p.casefold() for p in paths}) != len(paths):
        raise HTTPException(422, "The package must contain one SKILL.md and unique file paths.")
    prefix = manifests[0][: -len("SKILL.md")]
    if any(not p.startswith(prefix) for p in paths):
        raise HTTPException(422, "All files must be inside the skill directory.")
    if sum(len(d) for _, _, d in entries) > MAX_VERSION_BYTES or any(len(d) > MAX_FILE_BYTES for _, _, d in entries):
        raise HTTPException(422, "Package exceeds the size limit.")
    content = ""
    files = []
    listing = []
    for path, mode, data in sorted(entries):
        relative = path[len(prefix) :]
        listing.append(SkillFileRead(path=relative, mode=mode, size=len(data), sha256=sha256_hex(data)))
        if relative == "SKILL.md":
            try:
                content = data.decode("utf-8-sig")
            except UnicodeDecodeError as exc:
                raise HTTPException(422, "SKILL.md must be UTF-8.") from exc
        else:
            files.append(SkillFileIn(path=relative, mode=mode, content_base64=base64.b64encode(data).decode()))
    if not content.strip() or "\0" in content:
        raise HTTPException(422, "SKILL.md must contain text.")
    digest = hashlib.sha256(json.dumps([f.model_dump() for f in listing], sort_keys=True).encode()).hexdigest()
    name = PurePosixPath(prefix.rstrip("/")).name or "imported-skill"
    return PackagePreview(name=name, digest=digest, content=content, files=listing, source=kind), files
