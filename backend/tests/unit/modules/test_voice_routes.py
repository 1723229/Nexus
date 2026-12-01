from __future__ import annotations

import io

import pytest
from crudauth import Principal
from httpx import ASGITransport, AsyncClient

from src.infrastructure.auth.dependencies import get_current_principal
from src.infrastructure.integrations.voice.moss_asr import TranscriptionResult
from src.infrastructure.integrations.voice.qwen_tts import SpeechResult
from src.interfaces.main import app
from src.modules.voice.dependencies import _voice_service
from src.modules.voice.service import VoiceService


class _ASR:
    config = type("Config", (), {"max_bytes": 1024})()

    async def transcribe(self, upload, *, language=None):
        assert language == "zh"
        assert await upload.read() == b"audio"
        return TranscriptionResult("你好", [{"speaker": "S01"}], 1)

    async def transcribe_url(self, audio_url, *, language=None):
        assert audio_url == "https://cdn.example/audio.wav"
        assert language == "en"
        return TranscriptionResult("remote", [], 2)


class _TTS:
    config = type("Config", (), {"voices": ("vivian",)})()

    async def synthesize(self, text, *, voice=None):
        assert text == "hello"
        assert voice == "vivian"
        return SpeechResult(b"RIFF", "audio/wav")


@pytest.mark.asyncio
async def test_voice_compatibility_routes_keep_frontend_contract() -> None:
    service = VoiceService(asr=_ASR(), tts=_TTS(), default_voice="vivian")  # type: ignore[arg-type]

    async def principal():
        return Principal(user_id=1, transport="session")

    app.dependency_overrides[get_current_principal] = principal
    app.dependency_overrides[_voice_service] = lambda: service
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            config = await client.get("/api/files/speech/config/get")
            voices = await client.get("/api/files/speech/tts/voices")
            stt = await client.post(
                "/api/files/speech/stt",
                data={"language": "zh"},
                files={"audio": ("voice.wav", io.BytesIO(b"audio"), "audio/wav")},
            )
            stt_url = await client.post(
                "/api/files/speech/stt/url",
                json={"audio_url": "https://cdn.example/audio.wav", "language": "en"},
            )
            tts = await client.post("/api/files/speech/tts/manual", data={"input": "hello", "voice": "vivian"})
    finally:
        app.dependency_overrides = {}

    assert config.status_code == 200
    assert config.json()["sttExternal"] is True
    assert config.json()["ttsExternal"] is True
    assert voices.status_code == 200
    assert voices.json() == ["vivian"]
    assert stt.status_code == 200
    assert stt.json()["text"] == "你好"
    assert stt_url.status_code == 200
    assert stt_url.json()["text"] == "remote"
    assert tts.status_code == 200
    assert tts.headers["content-type"] == "audio/wav"
    assert tts.content == b"RIFF"

