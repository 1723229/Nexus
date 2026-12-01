from __future__ import annotations

from dataclasses import dataclass

from starlette.datastructures import UploadFile

from ...infrastructure.integrations.voice import MossASRAdapter, QwenTTSAdapter, SpeechResult, TranscriptionResult
from ..common.exceptions import ExternalProviderError


@dataclass(slots=True)
class VoiceService:
    asr: MossASRAdapter | None
    tts: QwenTTSAdapter | None
    default_voice: str

    async def transcribe(self, upload: UploadFile, *, language: str | None = None) -> TranscriptionResult:
        if self.asr is None:
            raise ExternalProviderError("voice-asr", 503, "ASR provider is not configured")
        return await self.asr.transcribe(upload, language=language)

    async def transcribe_url(self, audio_url: str, *, language: str | None = None) -> TranscriptionResult:
        if self.asr is None:
            raise ExternalProviderError("voice-asr", 503, "ASR provider is not configured")
        return await self.asr.transcribe_url(audio_url, language=language)

    async def synthesize(self, text: str, *, voice: str | None = None) -> SpeechResult:
        if self.tts is None:
            raise ExternalProviderError("voice-tts", 503, "TTS provider is not configured")
        return await self.tts.synthesize(text, voice=voice or self.default_voice)

    def voices(self) -> list[str]:
        if self.tts is None:
            return []
        return list(self.tts.config.voices)

    def config(self) -> dict[str, object]:
        stt_enabled = self.asr is not None
        tts_enabled = self.tts is not None
        return {
            "engineSTT": "external" if stt_enabled else "browser",
            "sttExternal": stt_enabled,
            "speechToText": True,
            "languageSTT": "",
            "autoTranscribeAudio": False,
            "decibelValue": -45,
            "autoSendText": -1,
            "engineTTS": "external" if tts_enabled else "browser",
            "ttsExternal": tts_enabled,
            "textToSpeech": True,
            "voice": self.default_voice if tts_enabled else "",
            "languageTTS": "",
            "automaticPlayback": False,
            "playbackRate": 1,
            "cacheTTS": False,
        }

