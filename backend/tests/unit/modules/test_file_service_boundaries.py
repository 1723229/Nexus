from __future__ import annotations

import pytest

from src.infrastructure.object_storage import MemoryObjectStorage
from src.modules.common.exceptions import StorageUnavailableError, ValidationError
from src.modules.file.service import FileService


class _ProjectGate:
    async def get_for_user(self, project_id: int, user_id: int, db: object) -> object:
        return object()


class _Session:
    def __init__(self, *, fail_commit: bool = False) -> None:
        self.fail_commit = fail_commit
        self.added: list[object] = []
        self.rolled_back = False

    def add(self, value: object) -> None:
        self.added.append(value)

    async def commit(self) -> None:
        if self.fail_commit:
            raise RuntimeError("database unavailable")

    async def rollback(self) -> None:
        self.rolled_back = True

    async def refresh(self, value: object) -> None:
        return None


class _UnavailableStorage(MemoryObjectStorage):
    async def put(self, key: str, content: bytes, content_type: str) -> None:
        raise TimeoutError("storage timeout")


@pytest.mark.asyncio
async def test_upload_rejects_content_over_limit_before_storage_write() -> None:
    storage = MemoryObjectStorage()
    service = FileService(storage, projects=_ProjectGate(), max_size_bytes=4)

    with pytest.raises(ValidationError):
        await service.create(1, 7, "notes.txt", "text/plain", b"12345", _Session())

    assert service.max_size_bytes == 4
    with pytest.raises(FileNotFoundError):
        await storage.get("projects/1/does-not-exist")


@pytest.mark.asyncio
async def test_upload_removes_object_when_database_commit_fails() -> None:
    storage = MemoryObjectStorage()
    service = FileService(storage, projects=_ProjectGate(), max_size_bytes=100)
    session = _Session(fail_commit=True)

    with pytest.raises(RuntimeError, match="database unavailable"):
        await service.create(1, 7, "notes.txt", "text/plain", b"notes", session)

    assert session.rolled_back is True
    assert len(storage._objects) == 0


@pytest.mark.asyncio
async def test_upload_maps_storage_timeout_to_a_diagnosable_domain_error() -> None:
    service = FileService(_UnavailableStorage(), projects=_ProjectGate(), max_size_bytes=100)

    with pytest.raises(StorageUnavailableError, match="could not accept"):
        await service.create(1, 7, "notes.txt", "text/plain", b"notes", _Session())
