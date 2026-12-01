from __future__ import annotations

from pydantic import BaseModel


class SpeechURLRequest(BaseModel):
    audio_url: str
    language: str | None = None
