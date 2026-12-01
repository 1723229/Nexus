from __future__ import annotations

import io
import json

import httpx
import pytest
from starlette.datastructures import UploadFile

from src.infrastructure.integrations.voice.moss_asr import MossASRAdapter, MossASRConfig
from src.infrastructure.integrations.voice.qwen_tts import QwenTTSAdapter, QwenTTSConfig
from src.modules.common.exceptions import ExternalProviderError, ValidationError


def upload_file() -> UploadFile:
    return UploadFile(file=io.BytesIO(b"audio-bytes"), filename="voice.wav", size=11)


@pytest.mark.asyncio
async def test_moss_transcription_preserves_segments_and_usage() -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = await request.aread()
        return httpx.Response(
            200,
            json={
                "text": "hello",
                "segments": [{"start": 0, "end": 1, "speaker": "SPEAKER_00", "text": "hello"}],
                "usage": {"seconds": 1},
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = MossASRAdapter(
        MossASRConfig(
            base_url="https://voice.example/v1",
            api_key="secret",
            model="moss-transcribe-diarize",
            timeout_seconds=30,
        ),
        client=client,
    )

    result = await adapter.transcribe(upload_file(), language="zh")
    await client.aclose()

    assert result.text == "hello"
    assert result.segments[0]["speaker"] == "SPEAKER_00"
    assert result.usage_seconds == 1
    assert seen["url"] == "https://voice.example/v1/audio/transcriptions"
    body = seen["body"]
    assert isinstance(body, bytes)
    assert b"moss-transcribe-diarize" in body
    assert b'\r\nContent-Disposition: form-data; name="language"\r\n\r\nzh' in body
    assert b"audio-bytes" in body


@pytest.mark.asyncio
async def test_moss_transcription_maps_provider_status_and_retry_after() -> None:
    async def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "7"}, text="busy")

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = MossASRAdapter(
        MossASRConfig(
            base_url="https://voice.example/v1",
            api_key="secret",
            model="moss-transcribe-diarize",
            timeout_seconds=30,
        ),
        client=client,
    )

    with pytest.raises(ExternalProviderError) as error:
        await adapter.transcribe(upload_file())
    await client.aclose()

    assert error.value.status_code == 429
    assert error.value.retry_after == "7"


@pytest.mark.asyncio
async def test_moss_url_transcription_uses_json_contract() -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["json"] = json.loads((await request.aread()).decode())
        return httpx.Response(200, json={"text": "remote", "segments": [], "usage": {"seconds": 2}})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = MossASRAdapter(
        MossASRConfig(
            base_url="https://voice.example/v1",
            api_key="secret",
            model="moss-transcribe-diarize",
            timeout_seconds=30,
        ),
        client=client,
    )

    result = await adapter.transcribe_url("https://cdn.example/audio.wav", language="en")
    await client.aclose()

    assert result.text == "remote"
    assert result.usage_seconds == 2
    assert seen["url"] == "https://voice.example/v1/audio/transcriptions/url"
    assert seen["json"] == {
        "audio_url": "https://cdn.example/audio.wav",
        "model": "moss-transcribe-diarize",
        "response_format": "verbose_json",
        "temperature": 0,
        "language": "en",
    }


@pytest.mark.asyncio
async def test_moss_url_transcription_rejects_non_http_urls() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    adapter = MossASRAdapter(
        MossASRConfig(
            base_url="https://voice.example/v1",
            api_key="secret",
            model="moss-transcribe-diarize",
        ),
        client=client,
    )

    with pytest.raises(ValidationError, match="http or https"):
        await adapter.transcribe_url("file:///tmp/audio.wav")
    await client.aclose()


@pytest.mark.asyncio
async def test_qwen_speech_uses_openai_compatible_payload() -> None:
    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["headers"] = dict(request.headers)
        seen["json"] = json.loads((await request.aread()).decode())
        return httpx.Response(200, content=b"RIFF-audio", headers={"content-type": "audio/wav"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    adapter = QwenTTSAdapter(
        QwenTTSConfig(
            base_url="https://voice.example/v1",
            api_key="secret",
            model="Qwen3-TTS-12Hz-0.6B-CustomVoice",
            timeout_seconds=30,
            voices=("vivian", "serena"),
        ),
        client=client,
    )

    result = await adapter.synthesize("hello", voice="vivian")
    await client.aclose()

    assert result.content == b"RIFF-audio"
    assert result.content_type == "audio/wav"
    assert seen["url"] == "https://voice.example/v1/audio/speech"
    assert seen["json"] == {
        "model": "Qwen3-TTS-12Hz-0.6B-CustomVoice",
        "input": "hello",
        "voice": "vivian",
        "response_format": "wav",
    }


@pytest.mark.asyncio
async def test_qwen_speech_rejects_unknown_voice() -> None:
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(500)))
    adapter = QwenTTSAdapter(
        QwenTTSConfig(
            base_url="https://voice.example/v1",
            api_key="secret",
            model="Qwen3-TTS-12Hz-0.6B-CustomVoice",
            timeout_seconds=30,
            voices=("vivian",),
        ),
        client=client,
    )

    with pytest.raises(ValidationError, match="Unknown voice"):
        await adapter.synthesize("hello", voice="unknown")
    await client.aclose()
