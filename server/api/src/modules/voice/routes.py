"""Authenticated dictation and read-aloud for the chat UI."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator, Coroutine
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, StringConstraints
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from ...infrastructure.auth.dependencies import get_current_principal
from ...infrastructure.config.settings import settings
from ..common.schemas import EncodableText
from .client import TTS_REQUEST_MAX_BYTES, json_bytes, speech_payload
from .exceptions import (
    VoiceDisabledError,
    VoiceInputTooLargeError,
    VoiceProviderError,
    VoiceTextTooLongError,
    VoiceUnsupportedVoiceError,
)
from .schemas import TranscriptionResult
from .service import VoiceService

router = APIRouter(prefix="/api/voice", tags=["Voice"], dependencies=[Depends(get_current_principal)])


class Capabilities(BaseModel):
    asr: bool
    tts: bool
    tts_max_chars: int
    tts_max_text_bytes: int


class SpeechInput(EncodableText):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


@router.get("/capabilities")
async def capabilities() -> Capabilities:
    overhead = json_bytes(speech_payload(settings, "", settings.tts_default_voice))
    return Capabilities(
        asr=settings.asr_configured,
        tts=settings.tts_configured and settings.tts_default_voice in settings.tts_voices,
        tts_max_chars=settings.tts_max_input_chars,
        tts_max_text_bytes=max(0, TTS_REQUEST_MAX_BYTES - overhead),
    )


async def voice_service() -> AsyncIterator[VoiceService]:
    async with VoiceService(settings) as service:
        try:
            yield service
        except (VoiceDisabledError, VoiceUnsupportedVoiceError) as error:
            raise HTTPException(503, str(error)) from error
        except (VoiceInputTooLargeError, VoiceTextTooLongError) as error:
            raise HTTPException(413, str(error)) from error
        except VoiceProviderError as error:
            if error.status_code in (413, 415, 422, 429):
                headers = {"Retry-After": error.retry_after} if error.status_code == 429 and error.retry_after else None
                raise HTTPException(error.status_code, "Voice provider declined this request.", headers=headers) from error
            raise HTTPException(502, "Voice provider did not return a usable result.") from error


VoiceDep = Annotated[VoiceService, Depends(voice_service)]


async def _while_connected[T](request: Request, operation: Coroutine[Any, Any, T]) -> T:
    # Both callers have consumed the request body, so receive() now waits for disconnect.
    async def disconnect() -> None:
        while (await request.receive())["type"] != "http.disconnect":
            pass

    upstream = asyncio.create_task(operation)
    listener = asyncio.create_task(disconnect())
    try:
        done, _ = await asyncio.wait((upstream, listener), return_when=asyncio.FIRST_COMPLETED)
        if upstream in done:
            return await upstream
        await listener
        raise HTTPException(499, "Client disconnected.")
    finally:
        upstream.cancel()
        listener.cancel()
        await asyncio.gather(upstream, listener, return_exceptions=True)


@router.post(
    "/transcriptions",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "properties": {"file": {"type": "string", "format": "binary"}},
                        "required": ["file"],
                    }
                }
            },
        }
    },
)
async def transcribe(request: Request, service: VoiceDep) -> TranscriptionResult:
    # Parse only after authentication. Bound chunked uploads as they arrive, before spooling the whole recording.
    if not service.settings.asr_configured:
        raise VoiceDisabledError("ASR is disabled.")
    if request.headers.get("content-type", "").split(";")[0].lower() != "multipart/form-data":
        raise HTTPException(415, "Expected a multipart recording.")

    async def limited_body() -> AsyncGenerator[bytes, None]:
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > service.settings.asr_max_bytes + 65536:  # multipart headers and boundary
                raise HTTPException(413, "Recording exceeds the configured size limit.")
            yield chunk

    try:
        form = await MultiPartParser(request.headers, limited_body(), max_files=1, max_fields=0).parse()
    except MultiPartException as error:
        raise HTTPException(422, "Invalid multipart recording.") from error
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile) or not file.size:
            raise HTTPException(422, "Supply a nonempty recording in the file field.")
        return await _while_connected(
            request,
            service.transcribe(file.file, size=file.size, filename=file.filename or "audio", content_type=file.content_type),
        )
    finally:
        await form.close()


@router.post("/speech", response_class=Response, responses={200: {"content": {"audio/wav": {}}}})
async def speech(request: Request, payload: SpeechInput, service: VoiceDep) -> Response:
    result = await _while_connected(request, service.synthesize(payload.text))
    return Response(result.content, media_type=result.media_type, headers={"Cache-Control": "no-store"})
