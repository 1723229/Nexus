"""Object storage boundary used by attachments.

The memory implementation keeps tests deterministic. A MinIO/S3 adapter can implement
the same protocol without changing file metadata or API code.
"""

import os
from typing import Protocol

import aioboto3
from aiobotocore.config import AioConfig  # type: ignore[import-untyped]

from .config.settings import get_settings


class ObjectStorage(Protocol):
    async def put(self, key: str, content: bytes, content_type: str) -> None: ...

    async def get(self, key: str) -> bytes: ...

    async def delete(self, key: str) -> None: ...

    async def presigned_url(self, key: str) -> str: ...


class MemoryObjectStorage:
    def __init__(self) -> None:
        self._objects: dict[str, tuple[bytes, str]] = {}

    async def put(self, key: str, content: bytes, content_type: str) -> None:
        self._objects[key] = (content, content_type)

    async def get(self, key: str) -> bytes:
        try:
            return self._objects[key][0]
        except KeyError as error:
            raise FileNotFoundError(key) from error

    async def delete(self, key: str) -> None:
        self._objects.pop(key, None)

    async def presigned_url(self, key: str) -> str:
        return f"/files/{key}"


class S3ObjectStorage:
    """S3-compatible storage for AWS S3 and MinIO deployments."""

    def __init__(
        self,
        *,
        endpoint_url: str | None,
        access_key: str,
        secret_key: str,
        bucket: str,
        public_endpoint_url: str | None = None,
    ) -> None:
        self.endpoint_url = endpoint_url
        self.access_key = access_key
        self.secret_key = secret_key
        self.bucket = bucket
        self.public_endpoint_url = public_endpoint_url

    def _client(self):
        return aioboto3.Session().client(
            "s3",
            endpoint_url=self.endpoint_url,
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key,
            # A failed private MinIO endpoint must return a diagnosable 503 to the
            # API instead of spending several retry rounds on one upload.
            config=AioConfig(
                proxies={},
                connect_timeout=10,
                read_timeout=30,
                retries={"mode": "standard", "max_attempts": 1},
            ),
        )

    async def put(self, key: str, content: bytes, content_type: str) -> None:
        async with self._client() as client:
            await client.put_object(Bucket=self.bucket, Key=key, Body=content, ContentType=content_type)

    async def get(self, key: str) -> bytes:
        async with self._client() as client:
            response = await client.get_object(Bucket=self.bucket, Key=key)
            return bytes(await response["Body"].read())

    async def delete(self, key: str) -> None:
        async with self._client() as client:
            await client.delete_object(Bucket=self.bucket, Key=key)

    async def presigned_url(self, key: str) -> str:
        async with self._client() as client:
            url = await client.generate_presigned_url("get_object", Params={"Bucket": self.bucket, "Key": key})
        url_text = str(url)
        if self.public_endpoint_url and self.endpoint_url:
            return url_text.replace(self.endpoint_url.rstrip("/"), self.public_endpoint_url.rstrip("/"), 1)
        return url_text


_shared_storage: ObjectStorage | None = None


def get_object_storage() -> ObjectStorage:
    """Return the process-wide storage adapter used by uploads and run workers.

    The memory adapter is intentionally process-local.  Sharing the adapter keeps
    a development upload visible to the run executor just like an S3-backed
    deployment, while callers that need isolation can still construct an adapter
    with ``build_object_storage`` or inject one explicitly.
    """
    global _shared_storage
    if _shared_storage is None:
        _shared_storage = build_object_storage()
    return _shared_storage


def build_object_storage() -> ObjectStorage:
    # Keep the platform-neutral names as the primary contract and accept the
    # deployment's S3 names as aliases so an existing MinIO configuration can
    # be reused without changing application code.
    settings = get_settings()
    endpoint = settings.OBJECT_STORAGE_ENDPOINT or settings.S3_ENDPOINT_URL
    access_key = settings.OBJECT_STORAGE_ACCESS_KEY or settings.S3_ACCESS_KEY
    secret_key = (
        settings.OBJECT_STORAGE_SECRET_KEY
        or os.getenv("OBJECT_STORAGE_SECRET")
        or settings.S3_SECRET_KEY
    )
    bucket = settings.OBJECT_STORAGE_BUCKET or settings.S3_BUCKET_NAME
    if not all((endpoint, access_key, secret_key, bucket)):
        return MemoryObjectStorage()
    assert access_key is not None
    assert secret_key is not None
    assert bucket is not None
    return S3ObjectStorage(
        endpoint_url=endpoint,
        access_key=access_key,
        secret_key=secret_key,
        bucket=bucket,
        public_endpoint_url=settings.OBJECT_STORAGE_PUBLIC_ENDPOINT or settings.S3_PUBLIC_ENDPOINT_URL,
    )
