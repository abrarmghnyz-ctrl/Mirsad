from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.app.config import get_backend_settings
from backend.app.models.media import VideoAnalysisResponse
from backend.app.services.video_analysis import (
    VideoAnalysisError,
    analyze_video,
)
from backend.app.services.video_validation import (
    VideoConfigurationError,
    VideoDecodeError,
    VideoLimitExceededError,
    UnsupportedVideoError,
    InvalidVideoError,
)


router = APIRouter(prefix="/api/v1/analyze/media", tags=["analysis"])


def _exception_chain(error: BaseException):
    current: BaseException | None = error
    while current is not None:
        yield current
        current = current.__cause__


def _map_video_error(error: VideoAnalysisError) -> HTTPException:
    chain = tuple(_exception_chain(error))

    if any(isinstance(item, VideoLimitExceededError) for item in chain):
        # Check the entire chain for duration-related messages
        chain_messages = " ".join(str(item) for item in chain).lower()
        if "duration" in chain_messages:
            return HTTPException(status_code=413, detail="Video duration exceeds the maximum allowed duration.")
        return HTTPException(status_code=413, detail="Video upload is too large.")
    if any(isinstance(item, UnsupportedVideoError) for item in chain):
        return HTTPException(status_code=415, detail="Video format is not supported.")
    if any(isinstance(item, InvalidVideoError) for item in chain):
        return HTTPException(status_code=422, detail="Video content is invalid.")
    if any(isinstance(item, VideoConfigurationError) for item in chain):
        return HTTPException(status_code=500, detail="Video analysis service is unavailable.")
    if any(isinstance(item, VideoDecodeError) for item in chain):
        return HTTPException(status_code=500, detail="Video decoding failed.")

    return HTTPException(status_code=500, detail="Video analysis failed.")


def _analysis_status_detail(result) -> str | None:
    if result.analysis_status == "insufficient_data":
        return result.analysis_status_detail or "No meaningful text or speech content could be extracted from the video."
    return result.analysis_status_detail


@router.post("/video", response_model=VideoAnalysisResponse)
async def post_video_analysis(file: UploadFile = File(...)) -> VideoAnalysisResponse:
    settings = get_backend_settings()
    chunks = []
    received = 0

    try:
        while True:
            chunk = await file.read(64 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > settings.max_video_upload_bytes:
                raise HTTPException(status_code=413, detail="Video upload is too large.")
            chunks.append(chunk)
    except HTTPException:
        raise
    except Exception as e:
        raise
    finally:
        await file.close()

    video_bytes = b"".join(chunks)

    try:
        result = analyze_video(video_bytes, file.filename)
    except VideoAnalysisError as exc:
        raise _map_video_error(exc)
    except Exception:
        raise HTTPException(status_code=500, detail="Video analysis failed.")

    # Convert dataclasses to dicts for Pydantic validation
    frame_results_data = [
        {
            "index": f.index,
            "timestamp_seconds": f.timestamp_seconds,
            "ocr_status": f.ocr_status,
            "extracted_text": f.extracted_text,
            "text_analysis": f.text_analysis,
            "ocr_error": f.ocr_error,
        }
        for f in result.frame_results
    ]

    audio_result_data = None
    if result.audio_result:
        audio_result_data = {
            "analysis_status": result.audio_result.analysis_status,
            "speech_status": result.audio_result.speech_status,
            "noise_status": result.audio_result.noise_status,
            "language_code": result.audio_result.language_code,
            "transcript": result.audio_result.transcript,
            "content_analysis": result.audio_result.content_analysis,
            "error": result.audio_result.error,
        }

    return VideoAnalysisResponse(
        media_type=result.media_type,
        analysis_status=result.analysis_status,
        container_format=result.container_format,
        duration_seconds=result.duration_seconds,
        width=result.width,
        height=result.height,
        frame_rate=result.frame_rate,
        video_codec=result.video_codec,
        has_audio=result.has_audio,
        audio_codec=result.audio_codec,
        audio_sample_rate=result.audio_sample_rate,
        audio_channel_count=result.audio_channel_count,
        audio_channel_layout=result.audio_channel_layout,
        frame_count=result.frame_count,
        analyzed_frame_count=result.analyzed_frame_count,
        frame_results=frame_results_data,
        audio_result=audio_result_data,
        overall_risk_level=result.overall_risk_level,
        overall_risk_score=result.overall_risk_score,
        evidence=result.evidence,
        limitations=result.limitations,
        recommendations=result.recommendations,
        analysis_status_detail=_analysis_status_detail(result),
    )