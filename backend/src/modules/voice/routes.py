from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, File, Form, UploadFile
from fastapi.responses import Response

from ...infrastructure.auth.deps import CurrentPrincipalDep
from ...infrastructure.database.session import local_session
from ..conversation.service import ConversationService
from .dependencies import VoiceServiceDep
from .schemas import SpeechURLRequest

router = APIRouter(tags=["Voice"])


@router.post("/stt")
async def speech_to_text(
    _: CurrentPrincipalDep,
    service: VoiceServiceDep,
    audio: UploadFile = File(...),
    language: str | None = Form(default=None),
) -> dict[str, Any]:
    result = await service.transcribe(audio, language=language)
    return {
        "text": result.text,
        "segments": result.segments,
        "usage": {"seconds": result.usage_seconds} if result.usage_seconds is not None else None,
    }


@router.post("/stt/url")
async def speech_to_text_url(
    _: CurrentPrincipalDep,
    service: VoiceServiceDep,
    body: SpeechURLRequest,
) -> dict[str, Any]:
    result = await service.transcribe_url(body.audio_url, language=body.language)
    return {
        "text": result.text,
        "segments": result.segments,
        "usage": {"seconds": result.usage_seconds} if result.usage_seconds is not None else None,
    }


@router.post("/tts/manual")
async def text_to_speech(
    _: CurrentPrincipalDep,
    service: VoiceServiceDep,
    input_text: str = Form(..., alias="input"),
    voice: str | None = Form(default=None),
) -> Response:
    result = await service.synthesize(input_text, voice=voice)
    return Response(content=result.content, media_type=result.content_type, headers={"Cache-Control": "no-store"})


@router.post("/tts", include_in_schema=False)
async def text_to_speech_legacy(
    principal: CurrentPrincipalDep,
    service: VoiceServiceDep,
    body: dict[str, Any] = Body(default_factory=dict),
) -> Response:
    text = body.get("text") if isinstance(body.get("text"), str) else None
    if text is None and body.get("messageId"):
        async with local_session() as db:
            message = await ConversationService().get_message(str(body["messageId"]), principal.user_id, db)
        text = message.content
    result = await service.synthesize(text or "", voice=body.get("voice"))
    return Response(content=result.content, media_type=result.content_type, headers={"Cache-Control": "no-store"})


@router.get("/tts/voices")
async def text_to_speech_voices(_: CurrentPrincipalDep, service: VoiceServiceDep) -> list[str]:
    return service.voices()


@router.get("/config/get")
async def speech_config(_: CurrentPrincipalDep, service: VoiceServiceDep) -> dict[str, object]:
    return service.config()

