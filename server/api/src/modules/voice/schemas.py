"""Internal result models for speech operations."""

from pydantic import BaseModel, Field, FiniteFloat


class TranscriptionSegment(BaseModel):
    """One diarized portion of an ASR response."""

    start: FiniteFloat
    end: FiniteFloat
    speaker: str | None = None
    text: str


class TranscriptionResult(BaseModel):
    """The stable ASR result consumed by the platform service layer."""

    text: str
    language: str | None = None
    segments: list[TranscriptionSegment] = Field(default_factory=list)
    duration_seconds: FiniteFloat | None = None


class SpeechResult(BaseModel):
    """Generated audio returned by the internal TTS service."""

    content: bytes
    media_type: str
    byte_count: int
