import pytest

from src.infrastructure.object_storage import MemoryObjectStorage, build_object_storage
from src.infrastructure.secrets import decrypt_secret, encrypt_secret
from src.wiring.settings import settings


@pytest.mark.asyncio
async def test_memory_object_storage_round_trip() -> None:
    storage = MemoryObjectStorage()
    await storage.put("files/a.txt", b"hello", "text/plain")

    assert await storage.get("files/a.txt") == b"hello"
    assert await storage.presigned_url("files/a.txt") == "/files/files/a.txt"
    await storage.delete("files/a.txt")
    with pytest.raises(FileNotFoundError):
        await storage.get("files/a.txt")


def test_storage_configuration_accepts_existing_secret_alias(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "OBJECT_STORAGE_ENDPOINT", "http://minio.local")
    monkeypatch.setattr(settings, "OBJECT_STORAGE_ACCESS_KEY", "access")
    monkeypatch.setattr(settings, "OBJECT_STORAGE_SECRET_KEY", "")
    monkeypatch.setattr(settings, "OBJECT_STORAGE_BUCKET", "attachments")
    monkeypatch.setattr(settings, "S3_SECRET_KEY", "")
    monkeypatch.setenv("OBJECT_STORAGE_SECRET", "secret")

    storage = build_object_storage()

    assert storage.__class__.__name__ == "S3ObjectStorage"
    assert storage.secret_key == "secret"


def test_provider_secret_round_trip_is_encrypted() -> None:
    ciphertext = encrypt_secret("provider-token")

    assert ciphertext != "provider-token"
    assert decrypt_secret(ciphertext) == "provider-token"
