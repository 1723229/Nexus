"""Async HTTP client for GPUStack's OpenAI-compatible speech endpoints."""

import json
from datetime import UTC
from email.utils import format_datetime, parsedate_to_datetime
from typing import Any, BinaryIO

import httpx

from .exceptions import VoiceProviderError
from .settings import VoiceSettings

TTS_REQUEST_MAX_BYTES = 32 * 1024


def speech_payload(settings: VoiceSettings, text: str, voice: str) -> dict[str, str]:
    return {"model": settings.tts_model, "input": text, "voice": voice, "response_format": settings.tts_response_format}


def json_bytes(value: object) -> int:
    """Wire size of httpx's compact UTF-8 JSON encoding."""
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _secret_value(value: Any) -> str:
    """Read a Pydantic secret or a plain string without exposing it in errors."""
    getter = getattr(value, "get_secret_value", None)
    return str(getter() if callable(getter) else value or "")


def _provider_detail(response: httpx.Response, secret: str) -> str:
    """Return a short provider detail with the configured key removed."""
    try:
        detail = response.text.strip()
    except httpx.HTTPError:
        detail = "request failed"

    if secret:
        detail = detail.replace(secret, "[REDACTED]")

    return detail[:500] or response.reason_phrase or "request failed"


def _retry_after(response: httpx.Response) -> str | None:
    value: str = response.headers.get("retry-after", "").strip()
    if not value or response.status_code != 429:
        return None
    if value.isascii() and value.isdecimal():
        return value
    try:
        date = parsedate_to_datetime(value)
        return format_datetime(date.astimezone(UTC) if date.tzinfo else date.replace(tzinfo=UTC), usegmt=True)
    except (ValueError, OverflowError):
        return None


class VoiceClient:
    """Small provider client with no retries so long ASR jobs are never duplicated."""

    def __init__(self, settings: VoiceSettings, http_client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._http_client = http_client or httpx.AsyncClient()
        self._owns_http_client = http_client is None

    async def aclose(self) -> None:
        """Close the HTTP client when this instance created it."""
        if self._owns_http_client:
            await self._http_client.aclose()

    async def transcribe(
        self,
        file: BinaryIO,
        *,
        filename: str,
        content_type: str | None = None,
    ) -> dict[str, Any]:
        """Send one audio file to the GPUStack ASR endpoint."""
        response = await self._request(
            "POST",
            f"{self.settings.asr_base_url}/audio/transcriptions",
            api_key=self.settings.asr_api_key,
            timeout=self.settings.asr_timeout_seconds,
            data={
                "model": self.settings.asr_model,
                "response_format": "verbose_json",
                "temperature": "0",
            },
            files={"file": (filename, file, content_type or "application/octet-stream")},
        )

        try:
            payload = response.json()
        except (TypeError, ValueError) as error:
            raise VoiceProviderError("Voice provider returned invalid transcription JSON.") from error

        if not isinstance(payload, dict):
            raise VoiceProviderError("Voice provider returned an invalid transcription response.")

        return payload

    async def synthesize(self, text: str, *, voice: str) -> tuple[bytes, str]:
        """Generate audio from text using the GPUStack TTS endpoint."""
        response = await self._request(
            "POST",
            f"{self.settings.tts_base_url}/audio/speech",
            api_key=self.settings.tts_api_key,
            timeout=self.settings.tts_timeout_seconds,
            json=speech_payload(self.settings, text, voice),
        )

        if not response.content:
            raise VoiceProviderError("Voice provider returned empty audio.")

        media_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        if media_type in ("", "application/octet-stream", "audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"):
            if response.content[:4] in (b"RIFF", b"RF64", b"BW64", b"RIFX") and response.content[8:12] == b"WAVE":
                return response.content, "audio/wav"
        elif media_type.startswith("audio/"):
            return response.content, media_type
        raise VoiceProviderError("Voice provider returned a non-audio response.")

    async def _request(
        self,
        method: str,
        url: str,
        *,
        api_key: Any,
        timeout: float,
        data: dict[str, str] | None = None,
        files: dict[str, Any] | None = None,
        json: dict[str, str] | None = None,
    ) -> httpx.Response:
        secret = _secret_value(api_key)
        headers = {"Authorization": f"Bearer {secret}"} if secret else {}

        try:
            response = await self._http_client.request(
                method,
                url,
                headers=headers,
                timeout=timeout,
                data=data,
                files=files,
                json=json,
            )
        except httpx.HTTPError as error:
            raise VoiceProviderError("Voice provider request failed.") from error

        if not response.is_success:
            detail = _provider_detail(response, secret)
            raise VoiceProviderError(
                f"Voice provider returned HTTP {response.status_code}: {detail}",
                status_code=response.status_code,
                retry_after=_retry_after(response),
            )

        return response
