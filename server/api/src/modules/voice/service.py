"""Internal service methods for ASR and TTS."""

from collections.abc import Mapping
from io import BytesIO
from typing import Any, BinaryIO

import httpx

from .client import TTS_REQUEST_MAX_BYTES, VoiceClient, json_bytes, speech_payload
from .exceptions import (
    VoiceDisabledError,
    VoiceInputTooLargeError,
    VoiceProviderError,
    VoiceTextTooLongError,
    VoiceUnsupportedVoiceError,
)
from .schemas import SpeechResult, TranscriptionResult, TranscriptionSegment
from .settings import VoiceSettings


def _remaining_size(file: BinaryIO) -> int | None:
    """Get the number of bytes available from the current stream position when possible."""
    try:
        current = file.tell()
        file.seek(0, 2)
        end = file.tell()
        file.seek(current)
    except (AttributeError, OSError, ValueError):
        return None

    return max(end - current, 0)


def _duration(payload: Mapping[str, Any]) -> float | None:
    value = payload.get("duration")
    usage = payload.get("usage")
    if isinstance(usage, Mapping):
        value = usage.get("seconds", value)
    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError) as error:
        raise VoiceProviderError("Voice provider returned an invalid audio duration.") from error


def _transcription_result(payload: Mapping[str, Any]) -> TranscriptionResult:
    raw_segments = payload.get("segments", [])
    text = payload.get("text", "")
    if ("text" not in payload and "segments" not in payload) or not isinstance(text, str):
        raise VoiceProviderError("Voice provider returned an invalid transcription response.")
    if raw_segments is None and "text" in payload:
        raw_segments = []
    if not isinstance(raw_segments, list):
        raise VoiceProviderError("Voice provider returned invalid transcription segments.")

    try:
        return TranscriptionResult(
            text=text,
            language=payload.get("language") if isinstance(payload.get("language"), str) else None,
            segments=[TranscriptionSegment.model_validate(segment) for segment in raw_segments],
            duration_seconds=_duration(payload),
        )
    except (TypeError, ValueError) as error:
        raise VoiceProviderError("Voice provider returned an invalid transcription response.") from error


class VoiceService:
    """Transcribe recordings and synthesize speech using the configured provider."""

    def __init__(
        self,
        settings: VoiceSettings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
        client: VoiceClient | None = None,
    ) -> None:
        self.settings = settings or VoiceSettings()
        self.client = client or VoiceClient(self.settings, http_client=http_client)

    async def transcribe(
        self,
        file: BinaryIO | bytes | bytearray | memoryview,
        *,
        filename: str = "audio",
        content_type: str | None = None,
        size: int | None = None,
    ) -> TranscriptionResult:
        """Transcribe one audio stream and preserve diarization segments."""
        if not self.settings.asr_configured:
            raise VoiceDisabledError("ASR is disabled.")

        source: BinaryIO
        measured_size: int | None
        if isinstance(file, (bytes, bytearray, memoryview)):
            source = BytesIO(bytes(file))
            measured_size = len(source.getbuffer())
        else:
            source = file
            measured_size = _remaining_size(source)

        effective_size = max(size or 0, measured_size or 0)
        if effective_size > self.settings.asr_max_bytes:
            raise VoiceInputTooLargeError(effective_size, self.settings.asr_max_bytes)

        payload = await self.client.transcribe(source, filename=filename, content_type=content_type)
        return _transcription_result(payload)

    async def synthesize(self, text: str, *, voice: str | None = None) -> SpeechResult:
        """Synthesize one text input into an audio response."""
        if not self.settings.tts_configured:
            raise VoiceDisabledError("TTS is disabled.")
        if len(text) > self.settings.tts_max_input_chars:
            raise VoiceTextTooLongError(len(text), self.settings.tts_max_input_chars)

        selected_voice = voice or self.settings.tts_default_voice
        if selected_voice not in self.settings.tts_voices:
            raise VoiceUnsupportedVoiceError(selected_voice, self.settings.tts_voices)

        size = json_bytes(speech_payload(self.settings, text, selected_voice))
        if size > TTS_REQUEST_MAX_BYTES:
            raise VoiceInputTooLargeError(size, TTS_REQUEST_MAX_BYTES)
        content, media_type = await self.client.synthesize(text, voice=selected_voice)
        return SpeechResult(content=content, media_type=media_type, byte_count=len(content))

    async def aclose(self) -> None:
        """Close an internally owned provider client."""
        await self.client.aclose()

    async def __aenter__(self) -> "VoiceService":
        return self

    async def __aexit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        await self.aclose()
