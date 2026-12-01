from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

import httpx
from starlette.datastructures import UploadFile

from ....modules.common.exceptions import ExternalProviderError, ValidationError
from .multipart import UploadMultipartStream


@dataclass(frozen=True, slots=True)
class MossASRConfig:
    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 28_800
    max_bytes: int = 1_073_741_824


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    text: str
    segments: list[dict[str, Any]]
    usage_seconds: float | int | None


class MossASRAdapter:
    provider = "moss-transcribe-diarize"

    def __init__(self, config: MossASRConfig, *, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.client = client

    async def transcribe(self, upload: UploadFile, *, language: str | None = None) -> TranscriptionResult:
        if upload.size is not None and upload.size > self.config.max_bytes:
            raise ValidationError(f"Audio exceeds {self.config.max_bytes} bytes")

        fields = {
            "model": self.config.model,
            "response_format": "verbose_json",
            "temperature": "0",
        }
        if language:
            fields["language"] = language
        stream = UploadMultipartStream(upload, fields)
        headers = {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": f"multipart/form-data; boundary={stream.boundary}",
        }
        content_length = stream.content_length()
        if content_length is not None:
            headers["Content-Length"] = str(content_length)

        response = await self._post(
            self.config.base_url.rstrip("/") + "/audio/transcriptions",
            headers=headers,
            content=stream,
        )
        return self._result(response)

    async def transcribe_url(self, audio_url: str, *, language: str | None = None) -> TranscriptionResult:
        normalized_url = audio_url.strip()
        parsed = urlparse(normalized_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValidationError("Audio URL must use http or https")

        payload: dict[str, Any] = {
            "audio_url": normalized_url,
            "model": self.config.model,
            "response_format": "verbose_json",
            "temperature": 0,
        }
        if language:
            payload["language"] = language

        response = await self._post(
            self.config.base_url.rstrip("/") + "/audio/transcriptions/url",
            headers={"Authorization": f"Bearer {self.config.api_key}"},
            json=payload,
        )
        return self._result(response)

    def _result(self, response: httpx.Response) -> TranscriptionResult:
        payload = self._json_payload(response)
        segments = payload.get("segments", [])
        usage = payload.get("usage", {})
        return TranscriptionResult(
            text=str(payload.get("text", "")),
            segments=[item for item in segments if isinstance(item, dict)],
            usage_seconds=usage.get("seconds") if isinstance(usage, dict) else None,
        )

    async def _post(self, url: str, **kwargs: Any) -> httpx.Response:
        timeout = httpx.Timeout(self.config.timeout_seconds, connect=min(10.0, self.config.timeout_seconds))
        client = self.client or httpx.AsyncClient(timeout=timeout)
        owned = self.client is None
        try:
            response = await client.post(url, **kwargs)
            if response.is_error:
                raise self._provider_error(response)
            return response
        except httpx.TimeoutException as error:
            raise ExternalProviderError(self.provider, 504, "provider timeout") from error
        except httpx.HTTPError as error:
            raise ExternalProviderError(self.provider, 502, str(error)) from error
        finally:
            if owned:
                await client.aclose()

    def _json_payload(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except (ValueError, json.JSONDecodeError) as error:
            raise ExternalProviderError(self.provider, 502, "provider returned invalid JSON") from error
        if not isinstance(payload, dict):
            raise ExternalProviderError(self.provider, 502, "provider returned an invalid response")
        return payload

    def _provider_error(self, response: httpx.Response) -> ExternalProviderError:
        return ExternalProviderError(
            self.provider,
            response.status_code,
            response.text[:500],
            retry_after=response.headers.get("Retry-After"),
        )

