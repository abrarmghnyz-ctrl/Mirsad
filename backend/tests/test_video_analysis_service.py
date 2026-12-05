import asyncio
from types import SimpleNamespace

import httpx
import pytest

from backend.app.main import app
from backend.app.models.media import VideoAnalysisResponse
from backend.app.services.audio_analysis import (
    AudioAnalysisUnavailableError,
    AudioAnalysisResult,
)
from backend.app.services.image_ocr import ImageOcrError, TesseractUnavailableError
from backend.app.services.video_analysis import (
    VideoAnalysisError,
    VideoAnalysisResult,
    analyze_video,
)
from backend.app.services.video_formats import (
    ExtractedAudio,
    ExtractedFrame,
    ProcessableVideo,
)
from backend.app.services.video_validation import UnsupportedVideoError
from backend.app.api.routes import video_analysis as video_route

API_PATH = "/api/v1/analyze/media/video"

TEST_SETTINGS = {
    "max_video_upload_bytes": 100 * 1024 * 1024,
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
    "audio_model_path": None,
}


def set_video_settings(monkeypatch, **overrides):
    settings = SimpleNamespace(**{**TEST_SETTINGS, **overrides})
    monkeypatch.setattr("backend.app.services.video_analysis.get_backend_settings", lambda: settings)
    return settings


def fake_video_stream(**overrides):
    base = dict(
        width=160,
        height=120,
        frame_rate=10.0,
        codec="h264",
        frame_count=5,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def fake_audio_stream(**overrides):
    base = dict(codec="aac", sample_rate=16000, channel_count=1, channel_layout="mono")
    base.update(overrides)
    return SimpleNamespace(**base)


def fake_audio_data(*, pcm=bytearray(b"\x00\x00" * 1000)):
    return ExtractedAudio(
        pcm_s16le_16khz_mono=pcm,
        sample_rate=16000,
        channel_count=1,
        channel_layout="mono",
        duration_seconds=2.0,
        decoded_samples_per_channel=len(pcm) // 2,
    )


def make_processable(*, frames=(), audio=None):
    return ProcessableVideo(
        container_format="mp4",
        video_stream=SimpleNamespace(
            video_stream=fake_video_stream(),
            audio_stream=fake_audio_stream() if audio is not None else None,
        ),
        audio_stream=fake_audio_stream() if audio is not None else None,
        file_size_bytes=1000,
        duration_seconds=2.0,
        extracted_frames=tuple(frames),
        extracted_audio=audio,
    )


def make_frame(index=0, timestamp=0.0):
    return ExtractedFrame(
        index=index,
        timestamp_seconds=timestamp,
        image_bytes=b"fake-frame-bytes",
        width=160,
        height=120,
    )


def fake_audio_analysis(*, speech_status="processed", language_code="ar", transcript=None):
    return AudioAnalysisResult(
        speech_status=speech_status,
        noise_status="not_significant",
        language_code=language_code,
        transcript=transcript,
    )


def patch_video_service(monkeypatch, processable, ocr_text_by_frame=None, audio_analysis=None):
    set_video_settings(monkeypatch)

    fake_image = SimpleNamespace(close=lambda: None)
    monkeypatch.setattr(
        "backend.app.services.video_analysis.decode_and_validate_image",
        lambda _bytes: fake_image,
    )
    monkeypatch.setattr(
        "backend.app.services.video_analysis.process_video_file",
        lambda _file_obj, _filename, _policy: processable,
    )

    if ocr_text_by_frame is not None:
        calls = {"n": 0}

        def fake_extract(_image):
            key = calls["n"]
            calls["n"] += 1
            result = ocr_text_by_frame[key] if key < len(ocr_text_by_frame) else ""
            if isinstance(result, Exception):
                raise result
            return result

        monkeypatch.setattr(
            "backend.app.services.video_analysis.extract_text_from_image", fake_extract
        )

    if audio_analysis is not None:
        monkeypatch.setattr(
            "backend.app.services.video_analysis.analyze_pcm_audio",
            lambda _pcm, _model_path: audio_analysis,
        )


def full_video_result(**overrides):
    base = dict(
        media_type="video",
        analysis_status="completed",
        container_format="mp4",
        duration_seconds=2.0,
        width=160,
        height=120,
        frame_rate=10.0,
        video_codec="h264",
        has_audio=True,
        audio_codec="aac",
        audio_sample_rate=16000,
        audio_channel_count=1,
        audio_channel_layout="mono",
        frame_count=5,
        analyzed_frame_count=1,
        frame_results=(),
        audio_result=None,
        overall_risk_level="low",
        overall_risk_score=0,
        evidence=[],
        limitations=["تحليل تجريبي."],
        recommendations=["تحقق independently."],
        analysis_status_detail=None,
    )
    base.update(overrides)
    return VideoAnalysisResult(**base)


async def request(path: str = API_PATH, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post(path, **kwargs)


# --- Audio transcript analyzer integration ---


def test_audio_analyzer_integration_preserves_transcript_and_language(monkeypatch):
    """Full audio transcript analyzer is used; transcript and language are preserved."""
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    audio_analysis = fake_audio_analysis(
        speech_status="processed",
        language_code="ar",
        transcript="كلمة المرور ورمز التحقق والتحويل المالي فوراً، من البنك.",
    )
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=[""],
        audio_analysis=audio_analysis,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.audio_result.analysis_status == "completed"
    assert result.audio_result.speech_status == "processed"
    assert result.audio_result.language_code == "ar"
    assert result.audio_result.transcript == "كلمة المرور ورمز التحقق والتحويل المالي فوراً، من البنك."
    content = result.audio_result.content_analysis
    assert content is not None
    assert content["analysis_status"] == "completed"
    assert content["risk_level"] == "high"
    assert content["risk_score"] is not None and content["risk_score"] >= 60
    evidence_ids = [item["id"] for item in content["evidence"]]
    assert "credential-request" in evidence_ids
    assert all(item.get("title") and item.get("explanation") for item in content["evidence"])
    # Arabic, user-facing explanations
    assert any("كلمة المرور" in item["explanation"] or "رمز" in item["explanation"] for item in content["evidence"])
    # Missing/usable audio does not make the video safe: speech risk drives overall
    assert result.overall_risk_level == "high"
    assert result.overall_risk_score is not None and result.overall_risk_score >= 60


def test_audio_medium_risk_integrates_into_overall(monkeypatch):
    """Audio medium risk combines with frame risk into the overall assessment."""
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    audio_analysis = fake_audio_analysis(
        speech_status="processed",
        language_code="ar",
        transcript="مبروك! فزت بجائزة مالية كبيرة.",
    )
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=[""],
        audio_analysis=audio_analysis,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    content = result.audio_result.content_analysis
    assert content["risk_level"] == "medium"
    assert result.overall_risk_level == "medium"
    assert result.overall_risk_score is not None and result.overall_risk_score >= 30
    assert any(item["id"] == "prize-or-offer" for item in content["evidence"])


def test_missing_audio_is_not_treated_as_safe(monkeypatch):
    """Suspicious frames keep a high overall risk when audio analysis failed."""
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=["رمز التحقق سيسرق حسابك"],
        audio_analysis=None,
    )
    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_pcm_audio",
        lambda _pcm, _model_path: (_ for _ in ()).throw(RuntimeError("boom")),
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.audio_result.analysis_status == "failed"
    assert result.audio_result.transcript is None
    assert result.overall_risk_level == "high"
    assert result.overall_risk_score is not None and result.overall_risk_score >= 60


# --- Empty / unavailable transcript handling ---


def test_empty_transcript_yields_no_audio_risk(monkeypatch):
    """Processed speech with an empty transcript contributes no risk and stays usable data."""
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    audio_analysis = fake_audio_analysis(speech_status="processed", language_code="ar", transcript="")
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=["مرحبا"],
        audio_analysis=audio_analysis,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.audio_result.analysis_status == "completed"
    assert result.audio_result.transcript == ""
    assert result.audio_result.content_analysis is None
    assert result.analysis_status == "completed"
    assert result.overall_risk_level == "low"


def test_null_transcript_handled_safely(monkeypatch):
    """Processed speech with a null transcript is handled without inventing a risk score."""
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    audio_analysis = fake_audio_analysis(speech_status="processed", language_code="ar", transcript=None)
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=[""],
        audio_analysis=audio_analysis,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.audio_result.transcript is None
    assert result.audio_result.content_analysis is None
    assert result.analysis_status == "insufficient_data"
    assert result.overall_risk_level == "insufficient_data"
    assert result.overall_risk_score is None
    assert "meaningful" in (result.analysis_status_detail or "").lower()


def test_unavailable_audio_is_distinct_from_empty_content(monkeypatch):
    """Audio model unavailability is reported as 'unavailable', not as safe content."""
    processable = make_processable(frames=(), audio=fake_audio_data())
    patch_video_service(monkeypatch, processable, ocr_text_by_frame=[], audio_analysis=None)
    monkeypatch.setattr(
        "backend.app.services.video_analysis.analyze_pcm_audio",
        lambda _pcm, _model_path: (_ for _ in ()).throw(AudioAnalysisUnavailableError("down")),
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.audio_result.analysis_status == "unavailable"
    assert "غير متاح" in (result.audio_result.error or "")
    assert result.analysis_status == "insufficient_data"
    assert result.overall_risk_score is None


# --- OCR statuses ---


def test_ocr_with_readable_text(monkeypatch):
    """Successful OCR with extracted text is 'completed' and text-security findings are kept."""
    processable = make_processable(frames=(make_frame(index=0, timestamp=0.5),), audio=None)
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=["تحويلات بنكية عاجلة"],
        audio_analysis=None,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    frame = result.frame_results[0]
    assert frame.ocr_status == "completed"
    assert frame.extracted_text == "تحويلات بنكية عاجلة"
    assert frame.text_analysis is not None
    assert result.analyzed_frame_count == 1
    assert result.analysis_status == "completed"
    ids = [item["id"] for item in result.evidence]
    assert "visual_urgency" in ids or "visual_bank" in ids


def test_ocr_with_no_readable_text(monkeypatch):
    """Successful OCR with no readable text is 'no_text', not a failure."""
    processable = make_processable(frames=(make_frame(),), audio=None)
    patch_video_service(monkeypatch, processable, ocr_text_by_frame=[""], audio_analysis=None)

    result = analyze_video(b"video-bytes", "test.mp4")

    frame = result.frame_results[0]
    assert frame.ocr_status == "no_text"
    assert frame.extracted_text == ""
    assert frame.text_analysis is None
    assert frame.ocr_error is None
    assert result.analyzed_frame_count == 1


def test_tesseract_unavailable_is_distinct_status(monkeypatch):
    """Tesseract unavailability is 'unavailable' with a safe diagnostic, not 'failed'."""
    processable = make_processable(frames=(make_frame(), make_frame(index=1, timestamp=1.0)), audio=None)
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=[TesseractUnavailableError("no binary"), TesseractUnavailableError("no binary")],
        audio_analysis=None,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    for frame in result.frame_results:
        assert frame.ocr_status == "unavailable"
        assert frame.extracted_text == ""
        assert frame.ocr_error is not None
        assert "تتبع" not in (frame.ocr_error or "") and "C:" not in (frame.ocr_error or "")


def test_ocr_failure_on_one_frame_discards_only_that_frame(monkeypatch):
    """One failing OCR frame must not discard successful results from other frames."""
    processable = make_processable(
        frames=(make_frame(), make_frame(index=1, timestamp=1.0)), audio=None
    )
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=[ImageOcrError("engine crash"), "نص صالح من الإطار الثاني"],
        audio_analysis=None,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.frame_results[0].ocr_status == "failed"
    assert result.frame_results[1].ocr_status == "completed"
    assert result.frame_results[1].extracted_text == "نص صالح من الإطار الثاني"
    # A failed frame is not "analyzed", but the successful frame is preserved.
    assert result.analyzed_frame_count == 1
    ids = [item["id"] for item in result.evidence]
    assert len(ids) == len(set(ids))


# --- Combined frame and audio evidence ---


def test_combined_frame_and_audio_evidence_without_duplicates(monkeypatch):
    """The same indicator in frame text and speech is reported once."""
    shared_text = "عاجل، كلمة المرور ورمز التحقق، يرجى توثيق الدخول الآن."
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    audio_analysis = fake_audio_analysis(
        speech_status="processed",
        language_code="ar",
        transcript=shared_text,
    )
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=[shared_text],
        audio_analysis=audio_analysis,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    ids = [item["id"] for item in result.evidence]
    assert len(ids) == len(set(ids)), f"duplicate evidence ids: {ids}"
    assert "urgency" in ids
    assert "credential-request" in ids
    assert any(item.get("title") for item in result.evidence if item["id"] == "urgency")
    assert result.overall_risk_level in ("medium", "high")
    assert result.overall_risk_score is not None and result.overall_risk_score >= 30


def test_frame_text_and_audio_visual_indicators_combined(monkeypatch):
    """Frame URL evidence and audio short-link evidence coexist without duplication."""
    processable = make_processable(
        frames=(make_frame(),),
        audio=fake_audio_data(),
    )
    audio_analysis = fake_audio_analysis(
        speech_status="processed",
        language_code="en",
        transcript="Check this short link https://bit.ly/xyz now.",
    )
    patch_video_service(
        monkeypatch,
        processable,
        ocr_text_by_frame=["https://example.com urgent"],
        audio_analysis=audio_analysis,
    )

    result = analyze_video(b"video-bytes", "test.mp4")

    ids = [item["id"] for item in result.evidence]
    assert "visual_url" in ids
    assert "short-link" in ids
    assert len(ids) == len(set(ids))


# --- Insufficient data ---


def test_insufficient_data_when_no_content(monkeypatch):
    """No frame text and no transcript means insufficient_data, not a safe low score."""
    processable = make_processable(frames=(make_frame(),), audio=None)
    patch_video_service(monkeypatch, processable, ocr_text_by_frame=["   "], audio_analysis=None)

    result = analyze_video(b"video-bytes", "test.mp4")

    assert result.analysis_status == "insufficient_data"
    assert result.overall_risk_level == "insufficient_data"
    assert result.overall_risk_score is None
    assert result.analysis_status_detail is not None


# --- API response compatibility ---


def test_api_response_passes_content_analysis(monkeypatch):
    """The API route exposes content_analysis and keeps the response schema compatible."""
    audio_result = SimpleNamespace(
        analysis_status="completed",
        speech_status="processed",
        noise_status="not_significant",
        language_code="ar",
        transcript="نص تجريبي",
        content_analysis={
            "risk_level": "low",
            "risk_score": 0,
            "classification": "no_strong_indicators",
            "evidence": [],
            "limitations": ["القيود الخاصة بالنص الصوتي."],
            "recommendations": ["تحقق من المصدر."],
            "analysis_status": "completed",
            "transcript_used": "نص تجريبي",
        },
        error=None,
    )
    result = full_video_result(audio_result=audio_result)

    def fake_analyze_video(video_bytes, filename):
        assert isinstance(video_bytes, bytes)
        return result

    monkeypatch.setattr("backend.app.services.video_analysis.analyze_video", fake_analyze_video)
    monkeypatch.setattr("backend.app.api.routes.video_analysis.analyze_video", fake_analyze_video)

    response = asyncio.run(request(files={"file": ("test.mp4", b"fake-video", "video/mp4")}))

    assert response.status_code == 200
    data = response.json()
    assert data["audio_result"]["analysis_status"] == "completed"
    assert data["audio_result"]["content_analysis"]["risk_level"] == "low"
    assert data["audio_result"]["content_analysis"]["evidence"] == []
    assert data["audio_result"]["transcript"] == "نص تجريبي"
    # Pydantic schema validates the response shape
    VideoAnalysisResponse.model_validate(data)


def test_invalid_video_extension_still_rejected(monkeypatch):
    """Validation behavior is unchanged by the audio/OCR rework."""

    def fake_analyze_video(video_bytes, filename):
        raise VideoAnalysisError("Video validation failed.") from UnsupportedVideoError("extension not supported")

    monkeypatch.setattr("backend.app.services.video_analysis.analyze_video", fake_analyze_video)
    monkeypatch.setattr("backend.app.api.routes.video_analysis.analyze_video", fake_analyze_video)

    response = asyncio.run(request(files={"file": ("test.xyz", b"video", "video/xyz")}))
    assert response.status_code == 415
    assert response.json() == {"detail": "Video format is not supported."}
