"""Configuration for the internal GPUStack speech clients."""

from collections.abc import Iterable
from typing import Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings

from ...infrastructure.config.base import config


def _voice_names(value: Any) -> tuple[str, ...]:
    """Turn a comma-separated environment value or a sequence into voice names."""
    if isinstance(value, str):
        values: Iterable[Any] = value.split(",")
    elif isinstance(value, Iterable):
        values = value
    else:
        raise TypeError("tts_voices must be a comma-separated string or a sequence")

    names = tuple(str(item).strip() for item in values if str(item).strip())
    if not names:
        raise ValueError("tts_voices must contain at least one voice")

    return names


class VoiceSettings(BaseSettings):
    """Settings shared by the internal ASR and TTS service methods."""

    asr_enabled: bool = config("VOICE_ASR_ENABLED", default=False, cast=bool)
    asr_base_url: str = config("VOICE_ASR_BASE_URL", default="")
    asr_api_key: SecretStr = SecretStr(config("VOICE_ASR_API_KEY", default=""))
    asr_model: str = config("VOICE_ASR_MODEL", default="moss-transcribe-diarize")
    asr_timeout_seconds: float = Field(default=config("VOICE_ASR_TIMEOUT_SECONDS", default=28800, cast=float), gt=0)
    asr_max_bytes: int = Field(default=config("VOICE_ASR_MAX_BYTES", default=1073741824, cast=int), gt=0)

    tts_enabled: bool = config("VOICE_TTS_ENABLED", default=False, cast=bool)
    tts_base_url: str = config("VOICE_TTS_BASE_URL", default="")
    tts_api_key: SecretStr = SecretStr(config("VOICE_TTS_API_KEY", default=""))
    tts_model: str = config("VOICE_TTS_MODEL", default="Qwen3-TTS-12Hz-0.6B-CustomVoice")
    tts_timeout_seconds: float = Field(default=config("VOICE_TTS_TIMEOUT_SECONDS", default=600, cast=float), gt=0)
    tts_default_voice: str = config("VOICE_TTS_DEFAULT_VOICE", default="vivian")
    tts_voices: tuple[str, ...] = Field(
        default=config("VOICE_TTS_VOICES", default="vivian,serena,uncle_fu,dylan,eric,ryan,aiden,ono_anna,sohee"),
        validate_default=True,
    )
    tts_response_format: str = config("VOICE_TTS_RESPONSE_FORMAT", default="wav")
    tts_max_input_chars: int = Field(default=config("VOICE_TTS_MAX_INPUT_CHARS", default=32768, cast=int), gt=0)

    @field_validator("asr_base_url", "tts_base_url", mode="before")
    @classmethod
    def _strip_base_url(cls, value: Any) -> str:
        return str(value or "").strip().rstrip("/")

    @field_validator("tts_default_voice", "tts_response_format", mode="before")
    @classmethod
    def _strip_text_settings(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("tts_voices", mode="before")
    @classmethod
    def _parse_voices(cls, value: Any) -> tuple[str, ...]:
        return _voice_names(value)

    @property
    def asr_configured(self) -> bool:
        return self.asr_enabled and bool(self.asr_base_url)

    @property
    def tts_configured(self) -> bool:
        return self.tts_enabled and bool(self.tts_base_url)

    @property
    def VOICE_ASR_ENABLED(self) -> bool:
        """Expose the conventional environment-style name to the app settings facade."""
        return self.asr_enabled

    @property
    def VOICE_ASR_BASE_URL(self) -> str:
        return self.asr_base_url

    @property
    def VOICE_ASR_API_KEY(self) -> SecretStr:
        return self.asr_api_key

    @property
    def VOICE_ASR_MODEL(self) -> str:
        return self.asr_model

    @property
    def VOICE_ASR_TIMEOUT_SECONDS(self) -> float:
        return self.asr_timeout_seconds

    @property
    def VOICE_ASR_MAX_BYTES(self) -> int:
        return self.asr_max_bytes

    @property
    def VOICE_TTS_ENABLED(self) -> bool:
        """Expose the conventional environment-style name to the app settings facade."""
        return self.tts_enabled

    @property
    def VOICE_TTS_BASE_URL(self) -> str:
        return self.tts_base_url

    @property
    def VOICE_TTS_API_KEY(self) -> SecretStr:
        return self.tts_api_key

    @property
    def VOICE_TTS_MODEL(self) -> str:
        return self.tts_model

    @property
    def VOICE_TTS_TIMEOUT_SECONDS(self) -> float:
        return self.tts_timeout_seconds

    @property
    def VOICE_TTS_DEFAULT_VOICE(self) -> str:
        return self.tts_default_voice

    @property
    def VOICE_TTS_VOICES(self) -> tuple[str, ...]:
        return self.tts_voices

    @property
    def VOICE_TTS_RESPONSE_FORMAT(self) -> str:
        return self.tts_response_format

    @property
    def VOICE_TTS_MAX_INPUT_CHARS(self) -> int:
        return self.tts_max_input_chars
