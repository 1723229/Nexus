from __future__ import annotations

from dataclasses import dataclass

import httpx

from ....modules.common.exceptions import ExternalProviderError, ValidationError


@dataclass(frozen=True, slots=True)
class QwenTTSConfig:
    base_url: str
    api_key: str
    model: str
    timeout_seconds: float = 600
    voices: tuple[str, ...] = ("vivian",)
    response_format: str = "wav"
    max_input_chars: int = 32_768


@dataclass(frozen=True, slots=True)
class SpeechResult:
    content: bytes
    content_type: str


class QwenTTSAdapter:
    provider = "qwen3-tts-12hz-0.6b-customvoice"

    def __init__(self, config: QwenTTSConfig, *, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.client = client

    async def synthesize(self, text: str, *, voice: str | None = None) -> SpeechResult:
        if not text.strip():
            raise ValidationError("Text is required")
        if len(text) > self.config.max_input_chars:
            raise ValidationError(f"Text exceeds {self.config.max_input_chars} characters")
        selected_voice = voice or self.config.voices[0]
        if selected_voice not in self.config.voices:
            raise ValidationError(f"Unknown voice: {selected_voice}")

        payload = {
            "model": self.config.model,
            "input": text,
            "voice": selected_voice,
            "response_format": self.config.response_format,
        }
        response = await self._post(
            self.config.base_url.rstrip("/") + "/audio/speech",
            json=payload,
            headers={"Authorization": f"Bearer {self.config.api_key}"},
        )
        if not response.content:
            raise ExternalProviderError(self.provider, 502, "provider returned empty audio")
        content_type = response.headers.get("content-type", "audio/wav").split(";", 1)[0].strip()
        return SpeechResult(content=response.content, content_type=content_type or "audio/wav")

    async def _post(self, url: str, **kwargs: object) -> httpx.Response:
        timeout = httpx.Timeout(self.config.timeout_seconds, connect=min(10.0, self.config.timeout_seconds))
        client = self.client or httpx.AsyncClient(timeout=timeout)
        owned = self.client is None
        try:
            response = await client.post(url, **kwargs)
            if response.is_error:
                raise ExternalProviderError(
                    self.provider,
                    response.status_code,
                    response.text[:500],
                    retry_after=response.headers.get("Retry-After"),
                )
            return response
        except httpx.TimeoutException as error:
            raise ExternalProviderError(self.provider, 504, "provider timeout") from error
        except httpx.HTTPError as error:
            raise ExternalProviderError(self.provider, 502, str(error)) from error
        finally:
            if owned:
                await client.aclose()

