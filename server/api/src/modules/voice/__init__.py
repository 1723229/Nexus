"""Internal GPUStack-backed speech capabilities."""

from .client import VoiceClient
from .exceptions import (
    VoiceDisabledError,
    VoiceError,
    VoiceInputTooLargeError,
    VoiceProviderError,
    VoiceTextTooLongError,
    VoiceUnsupportedVoiceError,
)
from .schemas import SpeechResult, TranscriptionResult, TranscriptionSegment
from .service import VoiceService
from .settings import VoiceSettings

__all__ = [
    "SpeechResult",
    "TranscriptionResult",
    "TranscriptionSegment",
    "VoiceClient",
    "VoiceDisabledError",
    "VoiceError",
    "VoiceInputTooLargeError",
    "VoiceProviderError",
    "VoiceService",
    "VoiceSettings",
    "VoiceTextTooLongError",
    "VoiceUnsupportedVoiceError",
]
