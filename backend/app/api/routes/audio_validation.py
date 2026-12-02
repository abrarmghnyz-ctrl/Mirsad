from __future__ import annotations

import threading
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.config import BackendSettings, get_backend_settings
from backend.app.services.audio_analysis import (
    AudioAnalysisUnavailableError,
    CompletedAudioAnalysis,
    analyze_audio_file,
)
from backend.app.services.audio_validation import (
    AudioConfigurationError,
    AudioDecodeError,
    AudioLimitExceededError,
    AudioValidationError,
    AudioValidationPolicy,
    InvalidAudioError,
    InvalidAudioFilenameError,
    InvalidWavError,
    UnsupportedAudioError,
    UnsupportedWavError,
)


AUDIO_VALIDATION_PATH = "/api/v1/analyze/media/audio"
_AUDIO_DECODE_SLOTS = threading.BoundedSemaphore(1)


class _AudioRequestTooLarge(Exception):
    pass


class AudioRequestBodyLimitMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope.get("path") != AUDIO_VALIDATION_PATH
            or scope.get("method") != "POST"
        ):
            await self.app(scope, receive, send)
            return

        maximum_bytes = get_backend_settings().max_audio_request_body_bytes
        received_bytes = 0
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received_bytes
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > maximum_bytes:
                    raise _AudioRequestTooLarge
            return message

        async def tracked_send(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except _AudioRequestTooLarge:
            if response_started:
                return
            response = JSONResponse(
                status_code=413,
                content={"detail": "Audio request body is too large."},
            )
            await response(scope, receive, send)


class AudioValidationResponse(BaseModel):
    feature: Literal["experimental_audio_input_validation"] = (
        "experimental_audio_input_validation"
    )
    status: Literal["validated"] = "validated"
    format: str
    codec: str
    sample_rate_hz: int
    channel_count: int
    channel_layout: Literal["mono", "stereo"]
    duration_seconds: float
    samples_per_channel: int
    data_bytes: int | None
    file_size_bytes: int | None
    speech_status: Literal[
        "processed",
        "silence",
        "no_speech",
        "unintelligible",
        "unsupported_language",
        "undetermined",
    ]
    noise_status: Literal[
        "significant_noise",
        "not_significant",
        "undetermined",
    ]
    language_code: str | None
    transcript: str | None


router = APIRouter(prefix="/api/v1/analyze/media", tags=["experimental audio"])


def _audio_validation_policy(settings: BackendSettings) -> AudioValidationPolicy:
    return AudioValidationPolicy(
        max_file_size_bytes=settings.max_audio_upload_bytes,
        max_riff_chunk_count=settings.max_audio_riff_chunk_count,
        max_audio_packet_count=settings.max_audio_packet_count,
        max_metadata_chunk_bytes=settings.max_audio_metadata_chunk_bytes,
        max_total_metadata_bytes=settings.max_audio_total_metadata_bytes,
        max_decoded_samples_per_channel=(
            settings.max_audio_decoded_samples_per_channel
        ),
        max_duration_seconds=settings.max_audio_duration_seconds,
        allowed_sample_rates=settings.allowed_audio_sample_rates,
        allowed_channel_counts=settings.allowed_audio_channel_counts,
        allowed_channel_layouts=settings.allowed_audio_channel_layouts,
    )


def _map_validation_error(error: Exception) -> HTTPException:
    if isinstance(error, AudioConfigurationError):
        return HTTPException(
            status_code=500,
            detail="Audio processing is temporarily unavailable.",
        )
    if isinstance(error, InvalidAudioFilenameError):
        return HTTPException(status_code=400, detail="Provide a valid audio filename.")
    if isinstance(error, AudioLimitExceededError):
        return HTTPException(status_code=413, detail="Audio file exceeds allowed limits.")
    if isinstance(error, (UnsupportedAudioError, UnsupportedWavError)):
        return HTTPException(
            status_code=415,
            detail="Audio format is not supported or does not match the filename.",
        )
    if isinstance(error, (InvalidAudioError, InvalidWavError, AudioDecodeError)):
        return HTTPException(
            status_code=422,
            detail="Audio file is invalid, corrupted, or incomplete.",
        )
    return HTTPException(
        status_code=500,
        detail="Audio processing could not be completed.",
    )


@router.post(
    "/audio",
    response_model=AudioValidationResponse,
    summary="Experimental audio validation and local speech analysis",
    description=(
        "Validates explicitly allowlisted audio containers and performs local "
        "speech and recording-quality assessment. It does not perform deepfake "
        "detection."
    ),
)
async def post_audio_validation(request: Request) -> AudioValidationResponse:
    form = None
    upload: UploadFile | None = None
    try:
        try:
            form = await request.form(max_files=1, max_fields=0)
        except StarletteHTTPException as exc:
            raise HTTPException(
                status_code=400,
                detail="Provide exactly one supported audio file and no additional fields.",
            ) from exc

        entries = form.multi_items()
        if (
            len(entries) != 1
            or entries[0][0] != "file"
            or not isinstance(entries[0][1], UploadFile)
        ):
            raise HTTPException(
                status_code=400,
                detail="Provide exactly one supported audio file and no additional fields.",
            )
        upload = entries[0][1]

        settings = get_backend_settings()
        try:
            policy = _audio_validation_policy(settings)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=500,
                detail="Audio validation is temporarily unavailable.",
            ) from exc

        if not _AUDIO_DECODE_SLOTS.acquire(blocking=False):
            raise HTTPException(
                status_code=503,
                detail="Audio processing is busy. Try again shortly.",
            )
        try:
            result: CompletedAudioAnalysis = await run_in_threadpool(
                analyze_audio_file,
                upload.file,
                upload.filename,
                policy,
                settings.audio_model_path,
            )
        except AudioAnalysisUnavailableError as exc:
            raise HTTPException(
                status_code=503,
                detail="Local audio analysis is temporarily unavailable.",
            ) from exc
        except AudioValidationError as exc:
            raise _map_validation_error(exc) from exc
        finally:
            _AUDIO_DECODE_SLOTS.release()

        return AudioValidationResponse(
            sample_rate_hz=result.sample_rate,
            format=result.audio_format,
            codec=result.codec,
            channel_count=result.channel_count,
            channel_layout=result.channel_layout,
            duration_seconds=result.duration_seconds,
            samples_per_channel=result.decoded_samples_per_channel,
            data_bytes=result.data_bytes,
            file_size_bytes=result.file_size_bytes,
            speech_status=result.speech_status,
            noise_status=result.noise_status,
            language_code=result.language_code,
            transcript=result.transcript,
        )
    finally:
        if form is not None:
            await form.close()
        elif upload is not None:
            await upload.close()
