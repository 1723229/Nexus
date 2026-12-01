from __future__ import annotations

from src.modules.voice.service import VoiceService


def test_voice_config_falls_back_to_browser_when_providers_are_missing() -> None:
    service = VoiceService(asr=None, tts=None, default_voice="vivian")

    config = service.config()

    assert config["engineSTT"] == "browser"
    assert config["sttExternal"] is False
    assert config["engineTTS"] == "browser"
    assert config["ttsExternal"] is False
    assert service.voices() == []

