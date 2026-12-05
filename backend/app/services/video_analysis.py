from __future__ import annotations

import io
import tempfile
from dataclasses import dataclass
from typing import Literal

from PIL import Image

from backend.app.models.analysis import AnalysisResponse, MAX_TEXT_LENGTH, utf16_code_unit_length
from backend.app.services.image_analysis import ImageAnalysisError, ImageAnalysisResult, analyze_image
from backend.app.services.image_validation import decode_and_validate_image
from backend.app.services.text_analysis import analyze_text
from backend.app.services.audio_analysis import (
    AudioAnalysisUnavailableError,
    AudioAnalysisResult,
    analyze_pcm_audio,
)
from backend.app.services.audio_content_analysis import analyze_audio_transcript
from backend.app.services.image_ocr import (
    ImageOcrError,
    TesseractUnavailableError,
    extract_text_from_image,
)
from backend.app.services.video_formats import (
    ExtractedAudio,
    ExtractedFrame,
    ProcessableVideo,
    process_video_file,
)
from backend.app.services.video_validation import (
    VideoConfigurationError,
    VideoDecodeError,
    VideoLimitExceededError,
    VideoValidationError,
    VideoValidationPolicy,
    VideoValidationResult,
    validate_video,
    validate_video_policy,
)
from backend.app.config import get_backend_settings


MediaType = Literal["video"]
VideoAnalysisStatus = Literal["completed", "insufficient_data"]
FrameOcrStatus = Literal["completed", "no_text", "failed"]
AudioAnalysisStatus = Literal["completed", "no_audio", "unavailable", "failed"]


@dataclass(frozen=True)
class FrameAnalysisResult:
    index: int
    timestamp_seconds: float
    ocr_status: FrameOcrStatus
    extracted_text: str
    text_analysis: AnalysisResponse | None
    ocr_error: str | None = None


@dataclass(frozen=True)
class VideoAudioAnalysisResult:
    analysis_status: AudioAnalysisStatus
    speech_status: str | None
    noise_status: str | None
    language_code: str | None
    transcript: str | None
    content_analysis: dict | None = None
    error: str | None = None


@dataclass(frozen=True)
class VideoAnalysisResult:
    media_type: MediaType
    analysis_status: VideoAnalysisStatus
    container_format: str
    duration_seconds: float
    width: int | None
    height: int | None
    frame_rate: float | None
    video_codec: str | None
    has_audio: bool
    audio_codec: str | None
    audio_sample_rate: int | None
    audio_channel_count: int | None
    audio_channel_layout: str | None
    frame_count: int
    analyzed_frame_count: int
    frame_results: tuple[FrameAnalysisResult, ...]
    audio_result: VideoAudioAnalysisResult | None
    overall_risk_level: str
    overall_risk_score: int | None
    evidence: list[dict]
    limitations: list[str]
    recommendations: list[str]
    analysis_status_detail: str | None = None


class VideoAnalysisError(RuntimeError):
    pass


_SUSPICIOUS_VISUAL_INDICATORS = {
    "qr_code": "QR code detected",
    "barcode": "Barcode detected",
    "url_text": "URL-like text detected",
    "phone_number": "Phone number detected",
    "bank_keywords": "Banking/financial keywords detected",
    "urgency_keywords": "Urgency/threat language detected",
    "credential_request": "Credential request detected",
    "prize_keywords": "Prize/lottery language detected",
    "verification_code": "Verification code request detected",
    "deepfake_artifact": "Potential synthetic media artifact",
}


def _analyze_frame_for_indicators(frame_result: FrameAnalysisResult) -> list[dict]:
    evidence = []
    text = frame_result.extracted_text.lower()

    if not text:
        return evidence

    import re

    if re.search(r'https?://|www\.|\.com|\.net|\.org|\.info|\.xyz|\.top|\.site', text):
        evidence.append({
            "id": "visual_url",
            "title": "رابط في محتوى الفيديو",
            "explanation": "يحتوي الإطار على نص يشبه رابطاً إلكترونياً، قد يُستخدم لتوجيه المشاهدين لموقع خارجي."
        })

    if re.search(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}', text):
        evidence.append({
            "id": "visual_phone",
            "title": "رقم هاتف في محتوى الفيديو",
            "explanation": "يحتوي الإطار على ما يشبه رقم هاتف، قد يُستخدم للاتصال الاحتيالي."
        })

    bank_keywords = ["بنك", "مصرف", "حساب", "بطاقة", "تحويل", "إيداع", "سحب", "رصيد", "بنكي",
                     "bank", "account", "card", "transfer", "deposit", "withdraw", "balance"]
    if any(kw in text for kw in bank_keywords):
        evidence.append({
            "id": "visual_bank",
            "title": "مصطلحات بنكية في الفيديو",
            "explanation": "يحتوي الإطار على كلمات مرتبطة بالخدمات المصرفية، وهو مؤشر شائع في محاولات الاحتيال المالي."
        })

    urgency_keywords = ["عاجل", "فوري", "سريع", "خلال ساعات", "آخر فرصة", "انتهاء", "مهل",
                        "urgent", "immediate", "hurry", "deadline", "expires", "limited time", "act now"]
    if any(kw in text for kw in urgency_keywords):
        evidence.append({
            "id": "visual_urgency",
            "title": "لغة الاستعجال في الفيديو",
            "explanation": "يستخدم الإطار عبارات تضغط على المشاهد للتصرف بسرعة دون تفكير، وهو تكتيك احتيالي شائع."
        })

    credential_keywords = ["رمز", "تحقق", "كلمة مرور", "سر", "معرّف", "بريد", "تسجيل دخول",
                           "code", "verify", "password", "secret", "credential", "login", "sign in", "otp"]
    if any(kw in text for kw in credential_keywords):
        evidence.append({
            "id": "visual_credential",
            "title": "طلب بيانات اعتماد في الفيديو",
            "explanation": "يطلب الإطار معلومات حساسة مثل رموز التحقق أو كلمات المرور، وهو مؤشر قوي على محاولة تصيد."
        })

    prize_keywords = ["جائزة", "فوز", "يانصيب", "مكافأة", "هدية", "مليون", "ربح",
                      "prize", "won", "winner", "lottery", "reward", "gift", "million", "congratulations"]
    if any(kw in text for kw in prize_keywords):
        evidence.append({
            "id": "visual_prize",
            "title": "لغة الجوائز في الفيديو",
            "explanation": "يحتوي الإطار على وعود بجوائز أو أرباح كبيرة، وهو نمط شائع في عمليات الاحتيال."
        })

    if re.search(r'\b\d{4,6}\b', text) and ("code" in text or "رمز" in text or "verification" in text or "تحقق" in text):
        evidence.append({
            "id": "visual_verification_code",
            "title": "طلب رمز تحقق في الفيديو",
            "explanation": "يظهر الإطار طلباً لرمز تحقق رقمي، وهو مؤشر قوي على محاولة استيلاء على الحساب."
        })

    return evidence


def _calculate_frame_risk(evidence_list: list[dict]) -> tuple[str, int]:
    if not evidence_list:
        return "low", 0

    high_risk_ids = {"visual_credential", "visual_verification_code", "visual_bank"}
    medium_risk_ids = {"visual_url", "visual_phone", "visual_urgency", "visual_prize"}

    high_count = sum(1 for e in evidence_list if e["id"] in high_risk_ids)
    medium_count = sum(1 for e in evidence_list if e["id"] in medium_risk_ids)

    if high_count >= 2:
        return "high", 75
    if high_count >= 1:
        return "high", 65
    if medium_count >= 3:
        return "high", 60
    if medium_count >= 2:
        return "medium", 40
    if medium_count >= 1:
        return "medium", 30
    return "low", 10


def _audio_content_risk(audio_result: VideoAudioAnalysisResult | None) -> tuple[str, int]:
    """Risk from the full audio transcript analyzer.

    Missing or unavailable audio contributes no risk (it is not treated as
    safe); only a completed content analysis contributes its level and score.
    """
    if not audio_result or audio_result.analysis_status != "completed":
        return "low", 0

    content = audio_result.content_analysis
    if not content or content.get("analysis_status") != "completed":
        return "low", 0

    level = content.get("risk_level")
    score = content.get("risk_score")
    if level in ("low", "medium", "high") and isinstance(score, int):
        return level, score
    return "low", 0


def _dedupe_evidence(*evidence_lists: list[dict] | None) -> list[dict]:
    """Merge evidence from frames, text, and speech without duplicate ids."""
    seen: set[str] = set()
    merged: list[dict] = []
    for evidence_list in evidence_lists:
        for item in evidence_list or []:
            evidence_id = item.get("id") if isinstance(item, dict) else None
            if not evidence_id or evidence_id in seen:
                continue
            seen.add(evidence_id)
            merged.append(item)
    return merged


def _combine_risks(frame_risk: tuple[str, int], audio_risk: tuple[str, int]) -> tuple[str, int | None]:
    frame_level, frame_score = frame_risk
    audio_level, audio_score = audio_risk

    level_priority = {"high": 3, "medium": 2, "low": 1, "insufficient_data": 0}

    if level_priority.get(frame_level, 0) >= level_priority.get(audio_level, 0):
        primary_level, primary_score = frame_level, frame_score
        secondary_score = audio_score
    else:
        primary_level, primary_score = audio_level, audio_score
        secondary_score = frame_score

    if primary_level == "insufficient_data":
        return "insufficient_data", None

    combined_score = primary_score
    if secondary_score > 0:
        combined_score = min(100, combined_score + secondary_score // 2)

    if combined_score >= 60:
        final_level = "high"
    elif combined_score >= 30:
        final_level = "medium"
    else:
        final_level = "low"

    return final_level, combined_score


def analyze_video(
    video_bytes: bytes,
    filename: str | None,
) -> VideoAnalysisResult:
    settings = get_backend_settings()
    policy = VideoValidationPolicy(
        max_file_size_bytes=settings.max_video_upload_bytes,
        max_duration_seconds=settings.max_video_duration_seconds,
        max_frame_count=settings.max_video_frame_count,
        max_dimension=settings.max_video_dimension,
        max_pixels=settings.max_video_pixels,
        allowed_containers=settings.allowed_video_containers,
        allowed_video_codecs=settings.allowed_video_codecs,
        allowed_audio_codecs=settings.allowed_video_audio_codecs,
    )

    file_obj = io.BytesIO(video_bytes)
    try:
        processable = process_video_file(file_obj, filename, policy)
    except VideoValidationError as exc:
        raise VideoAnalysisError("Video validation failed.") from exc
    except Exception as exc:
        raise VideoAnalysisError("Video processing failed.") from exc

    video_stream = processable.video_stream.video_stream if processable.video_stream else None
    audio_stream = processable.video_stream.audio_stream if processable.video_stream else None

    return _analyze_video_processable(processable, video_stream, audio_stream, settings)


def _analyze_video_processable(
    processable: ProcessableVideo,
    video_stream: object | None,
    audio_stream: object | None,
    settings: object,
) -> VideoAnalysisResult:
    frame_results: list[FrameAnalysisResult] = []
    frame_visual_evidence: list[dict] = []
    frame_text_evidence: list[dict] = []

    for frame in processable.extracted_frames:
        try:
            image = decode_and_validate_image(frame.image_bytes)
        except Exception:
            frame_results.append(FrameAnalysisResult(
                index=frame.index,
                timestamp_seconds=frame.timestamp_seconds,
                ocr_status="failed",
                extracted_text="",
                text_analysis=None,
                ocr_error="فشل معالجة الإطار.",
            ))
            continue

        try:
            extracted_text = ""
            ocr_status: FrameOcrStatus = "no_text"
            ocr_error: str | None = None
            try:
                extracted_text = extract_text_from_image(image)
            except TesseractUnavailableError:
                ocr_status = "unavailable"
                ocr_error = "أداة استخراج النصوص (Tesseract) غير متاحة."
                extracted_text = ""
            except ImageOcrError:
                ocr_status = "failed"
                ocr_error = "فشل استخراج النص من هذا الإطار."
                extracted_text = ""
            except Exception:
                ocr_status = "failed"
                ocr_error = "فشل استخراج النص من هذا الإطار."
                extracted_text = ""

            if not extracted_text or not extracted_text.strip():
                frame_result = FrameAnalysisResult(
                    index=frame.index,
                    timestamp_seconds=frame.timestamp_seconds,
                    ocr_status=ocr_status,
                    extracted_text=extracted_text,
                    text_analysis=None,
                    ocr_error=ocr_error,
                )
            elif utf16_code_unit_length(extracted_text) > MAX_TEXT_LENGTH:
                frame_result = FrameAnalysisResult(
                    index=frame.index,
                    timestamp_seconds=frame.timestamp_seconds,
                    ocr_status="completed",
                    extracted_text=extracted_text,
                    text_analysis=None,
                    ocr_error=ocr_error,
                )
            else:
                text_analysis = analyze_text(extracted_text)
                frame_result = FrameAnalysisResult(
                    index=frame.index,
                    timestamp_seconds=frame.timestamp_seconds,
                    ocr_status="completed",
                    extracted_text=extracted_text,
                    text_analysis=text_analysis,
                    ocr_error=ocr_error,
                )
        except Exception:
            frame_result = FrameAnalysisResult(
                index=frame.index,
                timestamp_seconds=frame.timestamp_seconds,
                ocr_status="failed",
                extracted_text="",
                text_analysis=None,
                ocr_error="فشل استخراج النص من هذا الإطار.",
            )
        finally:
            image.close()

        frame_results.append(frame_result)
        frame_visual_evidence.extend(_analyze_frame_for_indicators(frame_result))

        if frame_result.text_analysis is not None:
            for item in frame_result.text_analysis.evidence:
                frame_text_evidence.append({
                    "id": item.id,
                    "title": item.title,
                    "explanation": item.explanation,
                })

    audio_result = None
    if processable.extracted_audio:
        try:
            audio_analysis = analyze_pcm_audio(
                processable.extracted_audio.pcm_s16le_16khz_mono,
                settings.audio_model_path,
            )
            content_analysis_payload: dict | None = None
            if audio_analysis.transcript:
                content = analyze_audio_transcript(audio_analysis.transcript)
                content_analysis_payload = {
                    "risk_level": content.risk_level,
                    "risk_score": content.risk_score,
                    "classification": content.classification,
                    "evidence": [
                        {"id": item.id, "title": item.title, "explanation": item.explanation}
                        for item in content.evidence
                    ],
                    "limitations": list(content.limitations),
                    "recommendations": list(content.recommendations),
                    "analysis_status": content.analysis_status,
                    "transcript_used": content.transcript_used,
                }
            audio_result = VideoAudioAnalysisResult(
                analysis_status="completed",
                speech_status=audio_analysis.speech_status,
                noise_status=audio_analysis.noise_status,
                language_code=audio_analysis.language_code,
                transcript=audio_analysis.transcript,
                content_analysis=content_analysis_payload,
            )
        except AudioAnalysisUnavailableError:
            audio_result = VideoAudioAnalysisResult(
                analysis_status="unavailable",
                speech_status=None,
                noise_status=None,
                language_code=None,
                transcript=None,
                content_analysis=None,
                error="نموذج التحليل الصوتي المحلي غير متاح.",
            )
        except Exception:
            audio_result = VideoAudioAnalysisResult(
                analysis_status="failed",
                speech_status=None,
                noise_status=None,
                language_code=None,
                transcript=None,
                content_analysis=None,
                error="فشل تحليل الصوت.",
            )
    else:
        audio_result = VideoAudioAnalysisResult(
            analysis_status="no_audio",
            speech_status=None,
            noise_status=None,
            language_code=None,
            transcript=None,
            content_analysis=None,
        )

    audio_evidence: list[dict] = []
    if audio_result and audio_result.content_analysis:
        audio_evidence = list(audio_result.content_analysis.get("evidence", []))

    evidence = _dedupe_evidence(frame_visual_evidence, frame_text_evidence, audio_evidence)

    frame_risk = _calculate_frame_risk(frame_visual_evidence)
    audio_risk = _audio_content_risk(audio_result)
    overall_risk_level, overall_risk_score = _combine_risks(frame_risk, audio_risk)

    limitations = [
        "تحليل الفيديو تجريبي وقد لا يكتشف كل أنواع المحتوى المشبوه.",
        "يتم تحليل عدد محدود من الإطارات (حتى 50 إطاراً) ولا يتم فحص الفيديو بالكامل.",
        "تحليل الصوت يعتمد على نموذج محلي وقد لا يكون دقيقاً مع اللهجات أو الضوضاء العالية.",
        "النص المستخرج من OCR قد يكون ناقصاً أو خاطئاً اعتماداً على جودة الفيديو.",
        "لا يتضمن هذا التحليل كشف التزييف العميق (deepfake) أو التحقق من هوية المتحدث.",
    ]

    recommendations = [
        "راجع النتائج بعناية ولا تعتمد عليها وحدها لاتخاذ قرارات حاسمة.",
        "إذا ظهر محتوى مشبوه، تواصل مع الجهة المعنية عبر قنواتها الرسمية.",
        "لا تشارك بيانات حساسة (كلمات مرور، رموز تحقق) بناءً على محتوى فيديو.",
        "تحقق من مصدر الفيديو قبل اتخاذ أي إجراء بناءً عليه.",
    ]

    if audio_result and audio_result.error and audio_result.error not in limitations:
        limitations.append(audio_result.error)

    if audio_result and audio_result.content_analysis:
        for limitation in audio_result.content_analysis.get("limitations", []):
            if limitation and limitation not in limitations:
                limitations.append(limitation)
        for recommendation in audio_result.content_analysis.get("recommendations", []):
            if recommendation and recommendation not in recommendations:
                recommendations.append(recommendation)

    analyzed_frames = sum(1 for f in frame_results if f.ocr_status in ("completed", "no_text"))
    has_meaningful_content = any(f.extracted_text.strip() for f in frame_results) or (
        audio_result and audio_result.transcript
    )

    if not has_meaningful_content:
        analysis_status = "insufficient_data"
        overall_risk_level = "insufficient_data"
        overall_risk_score = None
        analysis_status_detail = "No meaningful text or speech content could be extracted from the video."
    else:
        analysis_status = "completed"
        analysis_status_detail = None

    return VideoAnalysisResult(
        media_type="video",
        analysis_status=analysis_status,
        container_format=processable.container_format,
        duration_seconds=processable.duration_seconds,
        width=video_stream.width if video_stream else None,
        height=video_stream.height if video_stream else None,
        frame_rate=video_stream.frame_rate if video_stream else None,
        video_codec=video_stream.codec if video_stream else None,
        has_audio=processable.extracted_audio is not None,
        audio_codec=audio_stream.codec if audio_stream else None,
        audio_sample_rate=audio_stream.sample_rate if audio_stream else None,
        audio_channel_count=audio_stream.channel_count if audio_stream else None,
        audio_channel_layout=audio_stream.channel_layout if audio_stream else None,
        frame_count=video_stream.frame_count if video_stream else 0,
        analyzed_frame_count=analyzed_frames,
        frame_results=tuple(frame_results),
        audio_result=audio_result,
        overall_risk_level=overall_risk_level,
        overall_risk_score=overall_risk_score,
        evidence=evidence,
        limitations=limitations,
        recommendations=recommendations,
        analysis_status_detail=analysis_status_detail,
    )
def analyze_video_file(
    file_obj: io.IOBase,
    filename: str | None,
    policy: VideoValidationPolicy | None = None,
) -> VideoAnalysisResult:
    settings = get_backend_settings()
    active_policy = validate_video_policy(policy or VideoValidationPolicy(
        max_file_size_bytes=settings.max_video_upload_bytes,
        max_duration_seconds=settings.max_video_duration_seconds,
        max_frame_count=settings.max_video_frame_count,
        max_dimension=settings.max_video_dimension,
        max_pixels=settings.max_video_pixels,
        allowed_containers=settings.allowed_video_containers,
        allowed_video_codecs=settings.allowed_video_codecs,
        allowed_audio_codecs=settings.allowed_video_audio_codecs,
    ))

    extension = filename.casefold().split('.')[-1] if filename and '.' in filename else ""
    if f".{extension}" not in SUPPORTED_VIDEO_EXTENSIONS:
        raise VideoValidationError("The video filename extension is not supported.")

    try:
        processable = process_video_file(file_obj, filename, active_policy)
    except VideoValidationError as exc:
        raise VideoAnalysisError("Video validation failed.") from exc
    except Exception as exc:
        raise VideoAnalysisError("Video processing failed.") from exc

    video_stream = processable.video_stream.video_stream if processable.video_stream else None
    audio_stream = processable.video_stream.audio_stream if processable.video_stream else None

    return _analyze_video_processable(processable, video_stream, audio_stream, settings)


SUPPORTED_VIDEO_EXTENSIONS = frozenset(
    {".mp4", ".m4v", ".mov", ".3gp", ".3g2", ".mkv", ".webm", ".avi", ".flv"}
)