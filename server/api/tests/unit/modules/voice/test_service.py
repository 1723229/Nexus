"""Tests for the internal ASR and TTS capability."""

import io
import json
import wave
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from src.modules.voice.client import TTS_REQUEST_MAX_BYTES, json_bytes, speech_payload
from src.modules.voice.exceptions import (
    VoiceDisabledError,
    VoiceInputTooLargeError,
    VoiceProviderError,
    VoiceTextTooLongError,
    VoiceUnsupportedVoiceError,
)
from src.modules.voice.service import VoiceService
from src.modules.voice.settings import VoiceSettings


def voice_settings(**overrides: Any) -> VoiceSettings:
    values: dict[str, Any] = {
        "asr_enabled": True,
        "asr_base_url": "https://voice.example.test/model/proxy/5/v1",
        "asr_api_key": SecretStr("asr-test-key"),
        "asr_model": "moss-transcribe-diarize",
        "asr_timeout_seconds": 30.0,
        "asr_max_bytes": 1024,
        "tts_enabled": True,
        "tts_base_url": "https://voice.example.test/v1",
        "tts_api_key": SecretStr("tts-test-key"),
        "tts_model": "Qwen3-TTS-12Hz-0.6B-CustomVoice",
        "tts_timeout_seconds": 30.0,
        "tts_default_voice": "vivian",
        "tts_voices": ("vivian", "serena"),
        "tts_response_format": "wav",
        "tts_max_input_chars": 32,
    }
    values.update(overrides)
    return VoiceSettings(**values)


@pytest.mark.asyncio
async def test_transcribe_sends_verbose_multipart_request_and_maps_segments() -> None:
    seen: dict[str, Any] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["authorization"] = request.headers["authorization"]
        seen["content_type"] = request.headers["content-type"]
        seen["body"] = await request.aread()
        return httpx.Response(
            200,
            json={
                "text": "你好",
                "language": "zh",
                "segments": [{"start": 0.0, "end": 1.2, "speaker": "SPEAKER_00", "text": "你好"}],
                "usage": {"seconds": 1.2},
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = VoiceService(voice_settings(), http_client=client)
        result = await service.transcribe(
            io.BytesIO(b"wav-data"),
            filename="sample.wav",
            content_type="audio/wav",
            size=8,
        )

    assert seen["url"] == "https://voice.example.test/model/proxy/5/v1/audio/transcriptions"
    assert seen["authorization"] == "Bearer asr-test-key"
    assert "multipart/form-data" in seen["content_type"]
    assert b'name="model"' in seen["body"]
    assert b"moss-transcribe-diarize" in seen["body"]
    assert b'name="response_format"' in seen["body"]
    assert b"verbose_json" in seen["body"]
    assert result.text == "你好"
    assert result.language == "zh"
    assert result.duration_seconds == 1.2
    assert result.segments[0].speaker == "SPEAKER_00"


@pytest.mark.asyncio
async def test_synthesize_sends_json_and_returns_audio_bytes() -> None:
    wav = io.BytesIO()
    with wave.open(wav, "wb") as audio:
        audio.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\0\0")

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/audio/speech"
        assert request.headers["authorization"] == "Bearer tts-test-key"
        assert json.loads(request.content) == {
            "model": "Qwen3-TTS-12Hz-0.6B-CustomVoice",
            "input": "你好，欢迎使用语音服务。",
            "voice": "serena",
            "response_format": "wav",
        }
        return httpx.Response(200, content=wav.getvalue(), headers={"content-type": "audio/wav"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = VoiceService(voice_settings(tts_max_input_chars=64), http_client=client)
        result = await service.synthesize("你好，欢迎使用语音服务。", voice="serena")

    assert result.content == wav.getvalue()
    assert result.media_type == "audio/wav"
    assert result.byte_count == len(wav.getvalue())


@pytest.mark.asyncio
async def test_disabled_asr_does_not_call_provider() -> None:
    called = False

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(500)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = VoiceService(voice_settings(asr_enabled=False), http_client=client)

        with pytest.raises(VoiceDisabledError):
            await service.transcribe(io.BytesIO(b"wav-data"), filename="sample.wav", size=8)

    assert called is False


@pytest.mark.asyncio
async def test_transcribe_rejects_audio_larger_than_configured_limit() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(500))) as client:
        service = VoiceService(voice_settings(asr_max_bytes=4), http_client=client)

        with pytest.raises(VoiceInputTooLargeError):
            await service.transcribe(io.BytesIO(b"12345"), filename="sample.wav", size=5)


@pytest.mark.asyncio
async def test_synthesize_rejects_unknown_voice_and_long_text() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(500))) as client:
        service = VoiceService(voice_settings(tts_max_input_chars=4), http_client=client)

        with pytest.raises(VoiceUnsupportedVoiceError):
            await service.synthesize("你好", voice="unknown")

        with pytest.raises(VoiceTextTooLongError):
            await service.synthesize("12345")


@pytest.mark.asyncio
async def test_provider_error_preserves_retry_after_without_exposing_api_key() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            headers={"retry-after": "7"},
            text="token=tts-test-key capacity exhausted",
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        service = VoiceService(voice_settings(), http_client=client)

        with pytest.raises(VoiceProviderError) as error:
            await service.synthesize("你好")

    assert error.value.status_code == 429
    assert error.value.retry_after == "7"
    assert "tts-test-key" not in str(error.value)
    assert "capacity exhausted" in str(error.value)


@pytest.mark.parametrize(("status", "content_type"), [(302, "audio/wav"), (200, "text/html"), (200, "application/json")])
async def test_synthesis_rejects_non_audio_or_redirect(status, content_type) -> None:
    transport = httpx.MockTransport(
        lambda r: httpx.Response(status, content=b"upstream body", headers={"content-type": content_type})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(VoiceProviderError):
            await VoiceService(voice_settings(), http_client=client).synthesize("hello")


@pytest.mark.parametrize(
    "payload",
    [
        {"error": {"message": "unavailable"}},
        {"text": {"status": "error"}},
        {"text": "", "segments": [None]},
        {"text": "hello", "duration": "NaN"},
        {"text": "", "segments": [{"start": 0, "end": "Infinity", "text": "hello"}]},
    ],
)
async def test_malformed_transcript_is_a_provider_failure(payload) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(VoiceProviderError):
            await VoiceService(voice_settings(), http_client=client).transcribe(b"clip")


@pytest.mark.parametrize(
    "payload",
    [
        {"text": "", "segments": []},
        {"segments": [{"start": 0, "end": 1, "text": "hello"}]},
    ],
)
async def test_valid_silence_or_segments_only_response(payload) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    async with httpx.AsyncClient(transport=transport) as client:
        result = await VoiceService(voice_settings(), http_client=client).transcribe(b"clip")
    assert [s.text for s in result.segments] == [s["text"] for s in payload["segments"]]


async def test_exact_json_wire_limit_and_one_more_byte() -> None:
    settings = voice_settings(tts_max_input_chars=TTS_REQUEST_MAX_BYTES)
    budget = TTS_REQUEST_MAX_BYTES - json_bytes(speech_payload(settings, "", settings.tts_default_voice))
    prefix = '中😀"\\'
    text = prefix + "a" * (budget - (json_bytes(prefix) - 2))
    sizes = []

    def provider(request: httpx.Request) -> httpx.Response:
        sizes.append(len(request.content))
        return httpx.Response(200, content=b"ID3audio", headers={"content-type": "audio/mpeg"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
        service = VoiceService(settings, http_client=client)
        await service.synthesize(text)
        with pytest.raises(VoiceInputTooLargeError):
            await service.synthesize(text + "a")
    assert sizes == [TTS_REQUEST_MAX_BYTES]


@pytest.mark.parametrize("operation", ["transcribe", "synthesize"])
async def test_missing_provider_url_is_unavailable(operation) -> None:
    settings = voice_settings(asr_base_url="", tts_base_url="")
    async with VoiceService(settings) as service:
        with pytest.raises(VoiceDisabledError):
            if operation == "transcribe":
                await service.transcribe(b"clip")
            else:
                await service.synthesize("hello")


async def test_wav_mime_with_a_non_wav_body_is_rejected() -> None:
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, text="audio temporarily unavailable", headers={"content-type": "audio/wav"})
    )
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(VoiceProviderError):
            await VoiceService(voice_settings(), http_client=client).synthesize("hello")


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("4", "4"),
        ("Wed, 09 Dec 2026 12:00:00 GMT", "Wed, 09 Dec 2026 12:00:00 GMT"),
        ("upstream diagnostic", None),
    ],
)
async def test_retry_after_contains_only_a_delay_or_http_date(header, expected):
    transport = httpx.MockTransport(lambda r: httpx.Response(429, headers={"retry-after": header}))
    async with httpx.AsyncClient(transport=transport) as client:
        with pytest.raises(VoiceProviderError) as error:
            await VoiceService(voice_settings(), http_client=client).synthesize("hello")
    assert error.value.retry_after == expected
