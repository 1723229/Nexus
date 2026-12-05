"""The platform gates voice calls and serves audio without exposing provider credentials."""

import httpx
import pytest

from src.modules.voice import routes
from src.modules.voice.client import TTS_REQUEST_MAX_BYTES
from src.modules.voice.exceptions import VoiceProviderError
from src.modules.voice.schemas import SpeechResult, TranscriptionResult

BASE = "/api/voice"


async def test_cookie_session_cannot_submit_without_csrf_header(client, test_user):
    login = await client.post("/api/v1/auth/login", data={"username": test_user["username"], "password": test_user["password"]})
    assert login.status_code == 200
    assert (await client.get(f"{BASE}/capabilities")).status_code == 200
    assert (await client.post(f"{BASE}/speech", json={"text": "hello"})).status_code == 403
    upload = await client.post(f"{BASE}/transcriptions", files={"file": ("clip.webm", b"sound")})
    assert upload.status_code == 403


@pytest.mark.parametrize("path", ["capabilities", "transcriptions", "speech"])
async def test_authentication_required(client, path):
    if path == "capabilities":
        response = await client.get(f"{BASE}/{path}")
    elif path == "transcriptions":
        response = await client.post(f"{BASE}/{path}", files={"file": ("a.wav", b"audio", "audio/wav")})
    else:
        response = await client.post(f"{BASE}/{path}", json={"text": "hello"})
    assert response.status_code == 401


async def test_capabilities_and_disabled_routes(auth_client, monkeypatch):
    monkeypatch.setattr(routes.settings, "tts_enabled", False)
    monkeypatch.setattr(routes.settings, "asr_enabled", False)
    caps = (await auth_client.get(f"{BASE}/capabilities")).json()
    assert set(caps) == {"asr", "tts", "tts_max_chars", "tts_max_text_bytes"}
    assert caps["asr"] is caps["tts"] is False
    assert 0 < caps["tts_max_text_bytes"] < TTS_REQUEST_MAX_BYTES
    assert (await auth_client.post(f"{BASE}/speech", json={"text": "x"})).status_code == 503
    assert (await auth_client.post(f"{BASE}/transcriptions", files={"file": ("a.wav", b"x")})).status_code == 503


async def test_upload_and_binary_playback(auth_client, monkeypatch):
    monkeypatch.setattr(routes.settings, "asr_enabled", True)
    monkeypatch.setattr(routes.settings, "asr_base_url", "http://voice.test")

    async def transcribe(self, source, *, filename, content_type, size):
        assert (source.read(), filename, content_type, size) == (b"sound", "clip.webm", "audio/webm", 5)
        return TranscriptionResult(text="hello")

    async def speak(self, text):
        assert text == "hello"
        return SpeechResult(content=b"sound", byte_count=5, media_type="audio/wav")

    monkeypatch.setattr(routes.VoiceService, "transcribe", transcribe)
    monkeypatch.setattr(routes.VoiceService, "synthesize", speak)
    answer = await auth_client.post(f"{BASE}/transcriptions", files={"file": ("clip.webm", b"sound", "audio/webm")})
    assert answer.json()["text"] == "hello"
    out = await auth_client.post(f"{BASE}/speech", json={"text": "hello"})
    assert (out.status_code, out.content, out.headers["content-type"]) == (200, b"sound", "audio/wav")
    assert out.headers["cache-control"] == "no-store"


async def test_rejects_empty_inputs_and_oversize_utf8_json(auth_client, monkeypatch):
    monkeypatch.setattr(routes.settings, "asr_enabled", True)
    monkeypatch.setattr(routes.settings, "asr_base_url", "http://voice.test")
    monkeypatch.setattr(routes.settings, "tts_enabled", True)
    monkeypatch.setattr(routes.settings, "tts_base_url", "http://voice.test")
    monkeypatch.setattr(routes.settings, "tts_max_input_chars", 32768)
    assert (await auth_client.post(f"{BASE}/speech", json={"text": "  "})).status_code == 422
    assert (await auth_client.post(f"{BASE}/transcriptions", files={"file": ("a.wav", b"")})).status_code == 422
    out = await auth_client.post(f"{BASE}/speech", json={"text": "语" * 12000})
    assert out.status_code == 413
    monkeypatch.setattr(routes.settings, "asr_max_bytes", 10)
    out = await auth_client.post(f"{BASE}/transcriptions", files={"file": ("clip.webm", b"x" * 70000)})
    assert out.status_code == 413


@pytest.mark.parametrize(("upstream", "expected"), [(429, 429), (401, 502), (500, 502)])
async def test_provider_errors_are_sanitized(auth_client: httpx.AsyncClient, monkeypatch, upstream, expected):
    async def fail(self, text):
        raise VoiceProviderError("private upstream detail", status_code=upstream, retry_after="15")

    monkeypatch.setattr(routes.VoiceService, "synthesize", fail)
    response = await auth_client.post(f"{BASE}/speech", json={"text": "hello"})
    assert response.status_code == expected
    assert "private upstream detail" not in response.text
    assert response.headers.get("retry-after") == ("15" if upstream == 429 else None)
