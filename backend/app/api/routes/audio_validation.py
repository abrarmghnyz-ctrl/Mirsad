from __future__ import annotations

import threading
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.config import BackendSettings, get_backend_settings
from backend.app.models.analysis import EvidenceItem
from backend.app.services.audio_analysis import (
    AudioAnalysisUnavailableError,
    CompletedAudioAnalysis,
    analyze_audio_file,
)
from backend.app.services.audio_content_analysis import AudioContentAnalysisResult, _INSUFFICIENT_RECOMMENDATION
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


class AudioContentAnalysisResponse(BaseModel):
    risk_level: Literal["low", "medium", "high", "insufficient_data"]
    risk_score: int | None = Field(
        default=None,
        ge=0,
        le=100,
        description="مؤشر خطر إرشادي (0-100)، ليس نسبة احتمال.",
    )
    classification: Literal[
        "no_strong_indicators", "potentially_suspicious", "insufficient_data"
    ]
    evidence: list[EvidenceItem]
    limitations: list[str]
    recommendations: list[str]
    analysis_status: Literal["completed", "insufficient_data"]
    transcript_used: str


class AudioAuthenticityResponse(BaseModel):
    status: Literal["unavailable", "inconclusive"]
    detail: str
    limitations: list[str]


class AudioTechnicalValidationResponse(BaseModel):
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


class AudioValidationResponse(BaseModel):
    feature: Literal["audio_security_analysis"] = "audio_security_analysis"
    status: Literal["completed"] = "completed"
    technical_validation: AudioTechnicalValidationResponse
    content_analysis: AudioContentAnalysisResponse
    authenticity: AudioAuthenticityResponse


router = APIRouter(prefix="/api/v1/analyze/media", tags=["audio security"])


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
    summary="Audio security analysis: technical validation, content risk, authenticity",
    description=(
        "Validates audio format, analyzes spoken content for security risk indicators, "
        "and reports on audio authenticity (deepfake detection is not available)."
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

        technical = AudioTechnicalValidationResponse(
            format=result.audio_format,
            codec=result.codec,
            sample_rate_hz=result.sample_rate,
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

        if result.content_analysis:
            content = AudioContentAnalysisResponse(
                risk_level=result.content_analysis.risk_level,
                risk_score=result.content_analysis.risk_score,
                classification=result.content_analysis.classification,
                evidence=result.content_analysis.evidence,
                limitations=result.content_analysis.limitations,
                recommendations=result.content_analysis.recommendations,
                analysis_status=result.content_analysis.analysis_status,
                transcript_used=result.content_analysis.transcript_used,
            )
        else:
            content = AudioContentAnalysisResponse(
                risk_level="insufficient_data",
                risk_score=None,
                classification="insufficient_data",
                evidence=[],
                limitations=["لا يوجد نص منقول لتحليله."],
                recommendations=[_INSUFFICIENT_RECOMMENDATION],
                analysis_status="insufficient_data",
                transcript_used="",
            )

        authenticity = AudioAuthenticityResponse(
            status="unavailable",
            detail="كشف التزييف العميق للصوت غير متاح في هذه النسخة.",
            limitations=[
                "لا يتم إجراء تحليل لأصالة التسجيل أو كشف التوليد بالذكاء الاصطناعي.",
                "قد يكون التسجيل حقيقياً أو معدلاً؛ هذا التحليل لا يثبت أي منهما.",
            ],
        )

        return AudioValidationResponse(
            technical_validation=technical,
            content_analysis=content,
            authenticity=authenticity,
        )
    finally:
        if form is not None:
            await form.close()
        elif upload is not None:
            await upload.close()
