import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from backend.app.main import app
from backend.app.models.analysis import AnalysisResponse, EvidenceItem
from backend.app.models.media import (
    VideoAnalysisResponse,
    FrameAnalysisResult,
    VideoAudioAnalysisResult,
)
from backend.app.services.video_analysis import VideoAnalysisError, VideoAnalysisResult
from backend.app.services.video_validation import (
    VideoDecodeError,
    VideoLimitExceededError,
    UnsupportedVideoError,
    InvalidVideoError,
    InvalidVideoFilenameError,
)
from backend.app.api.routes import video_analysis as video_route

API_PATH = "/api/v1/analyze/media/video"

TEST_SETTINGS = {
    "max_video_upload_bytes": 100 * 1024 * 1024,
    "max_video_request_body_bytes": 105 * 1024 * 1024,
    "max_video_duration_seconds": 300.0,
    "max_video_frame_count": 50,
    "max_video_dimension": 3840,
    "max_video_pixels": 8_000_000,
    "allowed_video_containers": frozenset(
        {"mov", "mp4", "m4v", "3gp", "3g2", "mj2", "matroska", "webm", "avi", "flv"}
    ),
    "allowed_video_codecs": frozenset(
        {"h264", "hevc", "vp8", "vp9", "av1", "mpeg4", "msmpeg4", "theora"}
    ),
    "allowed_video_audio_codecs": frozenset(
        {"aac", "mp3", "opus", "vorbis", "flac", "pcm_s16le", "pcm_s24le", "alac"}
    ),
    "max_image_upload_bytes": 10 * 1024 * 1024,
    "max_image_pixels": 12_000_000,
    "max_image_dimension": 6000,
    "tesseract_executable": r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    "tesseract_languages": "ara+eng",
    "max_audio_upload_bytes": 32 * 1024 * 1024,
    "max_audio_request_body_bytes": 34 * 1024 * 1024,
    "max_audio_duration_seconds": 180.0,
    "max_audio_decoded_samples_per_channel": 8_640_000,
    "max_audio_riff_chunk_count": 64,
    "max_audio_packet_count": 75_000,
    "max_audio_metadata_chunk_bytes": 256 * 1024,
    "max_audio_total_metadata_bytes": 1024 * 1024,
    "allowed_audio_sample_rates": frozenset(
        {8000, 16000, 22050, 24000, 32000, 44100, 48000}
    ),
    "allowed_audio_channel_counts": frozenset({1, 2}),
    "allowed_audio_channel_layouts": frozenset({"mono", "stereo"}),
    "audio_model_path": None,
}


def make_fake_video_result(
    *,
    analysis_status: str = "completed",
    has_audio: bool = True,
    frame_count: int = 10,
    analyzed_frame_count: int = 5,
) -> VideoAnalysisResult:
    """Create a fake video analysis result for testing."""
    text_result = AnalysisResponse(
        content_type="text",
        risk_level="low",
        risk_score=0,
        confidence=None,
        classification="no_strong_indicators",
        evidence=[],
        limitations=["rule-based limitation"],
        recommendations=["verify independently"],
        analysis_status="completed",
    )

    frame_results = [
        FrameAnalysisResult(
            index=i,
            timestamp_seconds=float(i) * 0.1,
            ocr_status="completed",
            extracted_text=f"Frame {i} text",
            text_analysis=text_result,
            ocr_error=None,
        )
        for i in range(analyzed_frame_count)
    ]

    audio_result = VideoAudioAnalysisResult(
        analysis_status="completed" if has_audio else "no_audio",
        speech_status="processed" if has_audio else None,
        noise_status="not_significant" if has_audio else None,
        language_code="en" if has_audio else None,
        transcript="Hello world" if has_audio else None,
        error=None,
    )

    return VideoAnalysisResult(
        media_type="video",
        analysis_status=analysis_status,
        container_format="mp4",
        duration_seconds=1.0,
        width=160,
        height=120,
        frame_rate=10.0,
        video_codec="h264",
        has_audio=has_audio,
        audio_codec="aac" if has_audio else None,
        audio_sample_rate=16000 if has_audio else None,
        audio_channel_count=1 if has_audio else None,
        audio_channel_layout="mono" if has_audio else None,
        frame_count=frame_count,
        analyzed_frame_count=analyzed_frame_count,
        frame_results=tuple(frame_results),
        audio_result=audio_result,
        overall_risk_level="low",
        overall_risk_score=10,
        evidence=[
            {"id": "visual_url", "title": "URL in video", "explanation": "Found URL-like text"}
        ],
        limitations=["Video analysis is experimental"],
        recommendations=["Verify independently"],
        analysis_status_detail=None,
    )


async def request(path: str = API_PATH, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.post(path, **kwargs)


def set_video_settings(monkeypatch, **overrides):
    settings = SimpleNamespace(**{**TEST_SETTINGS, **overrides})
    monkeypatch.setattr(video_route, "get_backend_settings", lambda: settings)
    return settings


def test_valid_video_returns_analysis_result(monkeypatch):
    """Test that a valid video file returns analysis results."""
    fake_result = make_fake_video_result()

    def fake_analyze_video(video_bytes, filename):
        assert isinstance(video_bytes, bytes)
        assert filename == "test.mp4"
        return fake_result

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("test.mp4", b"fake-video-content", "video/mp4")})
    )

    assert response.status_code == 200
    data = response.json()
    assert data["media_type"] == "video"
    assert data["analysis_status"] == "completed"
    assert data["container_format"] == "mp4"
    assert data["duration_seconds"] == 1.0
    assert data["width"] == 160
    assert data["height"] == 120
    assert data["frame_rate"] == 10.0
    assert data["video_codec"] == "h264"
    assert data["has_audio"] is True
    assert data["audio_codec"] == "aac"
    assert data["audio_sample_rate"] == 16000
    assert data["audio_channel_count"] == 1
    assert data["audio_channel_layout"] == "mono"
    assert data["frame_count"] == 10
    assert data["analyzed_frame_count"] == 5
    assert len(data["frame_results"]) == 5
    assert data["frame_results"][0]["index"] == 0
    assert data["frame_results"][0]["ocr_status"] == "completed"
    assert data["audio_result"]["analysis_status"] == "completed"
    assert data["audio_result"]["transcript"] == "Hello world"
    assert data["overall_risk_level"] == "low"
    assert data["overall_risk_score"] == 10
    assert len(data["evidence"]) == 1
    assert data["evidence"][0]["id"] == "visual_url"
    assert isinstance(data["limitations"], list)
    assert len(data["limitations"]) > 0
    assert isinstance(data["recommendations"], list)
    assert len(data["recommendations"]) > 0


def test_video_without_audio(monkeypatch):
    """Test video analysis without audio track."""
    fake_result = make_fake_video_result(has_audio=False)

    def fake_analyze_video(video_bytes, filename):
        return fake_result

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("silent.mp4", b"fake-video", "video/mp4")})
    )

    assert response.status_code == 200
    data = response.json()
    assert data["has_audio"] is False
    assert data["audio_codec"] is None
    assert data["audio_result"]["analysis_status"] == "no_audio"


def test_insufficient_data_result(monkeypatch):
    """Test video with insufficient data (no text/speech extracted)."""
    fake_result = make_fake_video_result(
        analysis_status="insufficient_data",
        analyzed_frame_count=0,
    )
    fake_result = VideoAnalysisResult(
        media_type="video",
        analysis_status="insufficient_data",
        container_format="mp4",
        duration_seconds=1.0,
        width=160,
        height=120,
        frame_rate=10.0,
        video_codec="h264",
        has_audio=False,
        audio_codec=None,
        audio_sample_rate=None,
        audio_channel_count=None,
        audio_channel_layout=None,
        frame_count=10,
        analyzed_frame_count=0,
        frame_results=(),
        audio_result=VideoAudioAnalysisResult(
            analysis_status="no_audio",
            speech_status=None,
            noise_status=None,
            language_code=None,
            transcript=None,
            error=None,
        ),
        overall_risk_level="insufficient_data",
        overall_risk_score=None,
        evidence=[],
        limitations=["No meaningful content extracted"],
        recommendations=["Verify independently"],
        analysis_status_detail="No meaningful text or speech content could be extracted from the video.",
    )

    def fake_analyze_video(video_bytes, filename):
        return fake_result

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("blank.mp4", b"blank-video", "video/mp4")})
    )

    assert response.status_code == 200
    data = response.json()
    assert data["analysis_status"] == "insufficient_data"
    assert data["overall_risk_level"] == "insufficient_data"
    assert data["overall_risk_score"] is None
    assert data["analyzed_frame_count"] == 0
    assert data["analysis_status_detail"] == (
        "No meaningful text or speech content could be extracted from the video."
    )


def test_invalid_video_extension_rejected(monkeypatch):
    """Test that unsupported video extensions are rejected."""
    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from UnsupportedVideoError("extension not supported")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("test.xyz", b"video", "video/xyz")})
    )
    assert response.status_code == 415
    assert response.json() == {"detail": "Video format is not supported."}


def test_invalid_video_content_rejected(monkeypatch):
    """Test that invalid video content returns 422."""
    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from InvalidVideoError("invalid content")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("test.mp4", b"not a video", "video/mp4")})
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Video content is invalid."}
    assert "invalid content" not in response.text


def test_empty_video_rejected(monkeypatch):
    """Test that empty video files are rejected."""
    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from InvalidVideoError("empty file")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("empty.mp4", b"", "video/mp4")})
    )
    assert response.status_code == 422


def test_oversized_video_rejected(monkeypatch):
    """Test that oversized videos are rejected at upload limit."""
    set_video_settings(monkeypatch, max_video_upload_bytes=100)

    def should_not_run(*args, **kwargs):
        raise AssertionError("analyze_video should not run for oversized upload")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        should_not_run,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        should_not_run,
    )

    response = asyncio.run(
        request(files={"file": ("large.mp4", b"x" * 200, "video/mp4")})
    )
    assert response.status_code == 413
    assert response.json() == {"detail": "Video upload is too large."}


def test_unsupported_video_codec_rejected(monkeypatch):
    """Test that unsupported video codecs are rejected."""
    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from UnsupportedVideoError("codec not supported")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("vp9.mp4", b"vp9-video", "video/mp4")})
    )
    assert response.status_code == 415
    assert response.json() == {"detail": "Video format is not supported."}


def test_unsupported_audio_codec_rejected(monkeypatch):
    """Test that unsupported audio codecs are rejected."""
    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from UnsupportedVideoError("audio codec not supported")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("mp3_audio.mp4", b"mp3-audio", "video/mp4")})
    )
    assert response.status_code == 415
    assert response.json() == {"detail": "Video format is not supported."}


def test_video_filename_validation(monkeypatch):
    """Test that filename validation works correctly."""
    fake_result = make_fake_video_result()

    def fake_analyze_video_valid(video_bytes, filename):
        assert filename == "valid.mp4"
        return fake_result

    def fake_analyze_video_invalid_ext(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from UnsupportedVideoError("no extension")

    def fake_analyze_video_path_traversal(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from InvalidVideoFilenameError("path traversal")

    # Patch only the route module's binding
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video_valid,
    )

    # Valid filename
    response = asyncio.run(
        request(files={"file": ("valid.mp4", b"video", "video/mp4")})
    )
    assert response.status_code == 200

    # Invalid filename - no extension
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video_invalid_ext,
    )
    response = asyncio.run(
        request(files={"file": ("noext", b"video", "video/mp4")})
    )
    assert response.status_code == 415

    # Invalid filename - path traversal attempt
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video_path_traversal,
    )
    response = asyncio.run(
        request(files={"file": ("../evil.mp4", b"video", "video/mp4")})
    )
    assert response.status_code == 422


def test_invalid_response_rejected(monkeypatch):
    """Test that invalid analysis responses are rejected."""
    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video processing failed.")

    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_video",
        fake_analyze_video,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    response = asyncio.run(
        request(files={"file": ("test.mp4", b"video", "video/mp4")})
    )
    assert response.status_code == 500
    assert response.json() == {"detail": "Video analysis failed."}


def test_validation_error_mapping(monkeypatch):
    """Test that validation errors are mapped to correct HTTP status codes."""
    def make_fake_analyze(exc):
        def fake_analyze_video(video_bytes, filename):
            raise VideoAnalysisError("Video validation failed.") from exc
        return fake_analyze_video

    video_bytes = b"test-video"
    for exc, expected_status in [
        (VideoLimitExceededError("too large"), 413),
        (UnsupportedVideoError("not supported"), 415),
        (InvalidVideoError("invalid content"), 422),
        (VideoDecodeError("decode failed"), 500),
        (Exception("config error"), 500),
    ]:
        fake_fn = make_fake_analyze(exc)
        monkeypatch.setattr(
            "backend.app.services.video_analysis.analyze_video",
            fake_fn,
        )
        monkeypatch.setattr(
            "backend.app.api.routes.video_analysis.analyze_video",
            fake_fn,
        )

        response = asyncio.run(
            request(files={"file": ("test.mp4", video_bytes, "video/mp4")})
        )
        assert response.status_code == expected_status


def test_malformed_multipart_rejected(monkeypatch):
    """Test that malformed multipart requests are rejected."""
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async def make_request():
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Send without file field
            return await client.post(API_PATH, data={"field": "value"})
    response = asyncio.run(make_request())
    # FastAPI returns 422 for missing required form fields
    assert response.status_code == 422


def test_multiple_files_rejected(monkeypatch):
    """Test that multiple files in request - FastAPI uses last file."""
    fake_result = make_fake_video_result()

    def fake_analyze_video(video_bytes, filename):
        assert filename == "test2.mp4"  # FastAPI uses last file with same field name
        return fake_result

    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    video_bytes = b"fake-video"
    async def make_request():
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # Send multiple files with the same field name
            return await client.post(
                API_PATH,
                files=[
                    ("file", ("test1.mp4", video_bytes, "video/mp4")),
                    ("file", ("test2.mp4", video_bytes, "video/mp4")),
                ],
            )
    response = asyncio.run(make_request())
    # FastAPI takes the last file with the same field name
    assert response.status_code == 200


def test_uploaded_file_closed_after_success(monkeypatch):
    """Test that uploaded file is closed after successful analysis."""
    fake_result = make_fake_video_result()
    state = {"closed": False}

    class ClosingUpload:
        filename = "test.mp4"

        async def read(self, _size):
            return b""

        async def close(self):
            state["closed"] = True

    def fake_analyze_video(video_bytes, filename):
        return fake_result

    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    result = asyncio.run(video_route.post_video_analysis(ClosingUpload()))

    assert state["closed"] is True
    assert result.analysis_status == "completed"


def test_uploaded_file_closed_after_failure(monkeypatch):
    """Test that uploaded file is closed after analysis failure."""
    state = {"closed": False}

    class ClosingUpload:
        async def read(self, _size):
            return b""

        async def close(self):
            state["closed"] = True

    def fake_analyze_video(video_bytes, filename):
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(
        "backend.app.api.routes.video_analysis.analyze_video",
        fake_analyze_video,
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(video_route.post_video_analysis(ClosingUpload()))

    assert state["closed"] is True
    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Video analysis failed."
    assert "sensitive internal detail" not in str(exc_info.value)
