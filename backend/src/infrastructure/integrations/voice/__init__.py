"""Voice provider adapters."""

from .moss_asr import MossASRAdapter, MossASRConfig, TranscriptionResult
from .qwen_tts import QwenTTSAdapter, QwenTTSConfig, SpeechResult

__all__ = [
    "MossASRAdapter",
    "MossASRConfig",
    "QwenTTSAdapter",
    "QwenTTSConfig",
    "SpeechResult",
    "TranscriptionResult",
]

