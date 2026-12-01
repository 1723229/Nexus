from __future__ import annotations

from typing import Annotated

from fastapi import Depends

from ...infrastructure.config.settings import get_settings
from ...infrastructure.integrations.voice import MossASRAdapter, MossASRConfig, QwenTTSAdapter, QwenTTSConfig
from .service import VoiceService


def _voice_service() -> VoiceService:
    settings = get_settings()
    asr = None
    if settings.VOICE_ASR_ENABLED and settings.VOICE_ASR_BASE_URL and settings.VOICE_ASR_API_KEY:
        asr = MossASRAdapter(
            MossASRConfig(
                base_url=settings.VOICE_ASR_BASE_URL,
                api_key=settings.VOICE_ASR_API_KEY,
                model=settings.VOICE_ASR_MODEL,
                timeout_seconds=settings.VOICE_ASR_TIMEOUT_SECONDS,
                max_bytes=settings.VOICE_ASR_MAX_BYTES,
            )
        )
    voices = tuple(item.strip() for item in settings.VOICE_TTS_VOICES.split(",") if item.strip())
    tts = None
    if settings.VOICE_TTS_ENABLED and settings.VOICE_TTS_BASE_URL and settings.VOICE_TTS_API_KEY and voices:
        tts = QwenTTSAdapter(
            QwenTTSConfig(
                base_url=settings.VOICE_TTS_BASE_URL,
                api_key=settings.VOICE_TTS_API_KEY,
                model=settings.VOICE_TTS_MODEL,
                timeout_seconds=settings.VOICE_TTS_TIMEOUT_SECONDS,
                voices=voices,
                response_format=settings.VOICE_TTS_RESPONSE_FORMAT,
                max_input_chars=settings.VOICE_TTS_MAX_INPUT_CHARS,
            )
        )
    return VoiceService(asr=asr, tts=tts, default_voice=settings.VOICE_TTS_DEFAULT_VOICE)


VoiceServiceDep = Annotated[VoiceService, Depends(_voice_service)]

