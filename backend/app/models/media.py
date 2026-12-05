from typing import Literal

from pydantic import BaseModel

from backend.app.models.analysis import (
    AnalysisResponse,
    Classification,
    EvidenceItem,
    RiskLevel,
)


MediaType = Literal["image", "video", "file"]
MediaAnalysisStatus = Literal["completed", "insufficient_data"]
OcrStatus = Literal["completed", "no_text", "failed"]
AudioAnalysisStatus = Literal["completed", "no_audio", "unavailable", "failed"]
FileContentType = Literal["text", "image", "binary", "unsupported"]


class FrameAnalysisResult(BaseModel):
    index: int
    timestamp_seconds: float
    ocr_status: OcrStatus
    extracted_text: str
    text_analysis: AnalysisResponse | None
    ocr_error: str | None = None


class VideoAudioAnalysisResult(BaseModel):
    analysis_status: AudioAnalysisStatus
    speech_status: str | None
    noise_status: str | None
    language_code: str | None
    transcript: str | None
    content_analysis: dict | None = None
    error: str | None = None


class ImageAnalysisResponse(BaseModel):
    media_type: Literal["image"]
    analysis_status: MediaAnalysisStatus
    ocr_status: OcrStatus
    extracted_text: str
    text_analysis: AnalysisResponse | None
    analysis_status_detail: str | None = None


class VideoAnalysisResponse(BaseModel):
    media_type: Literal["video"]
    analysis_status: MediaAnalysisStatus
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
    frame_results: list[FrameAnalysisResult]
    audio_result: VideoAudioAnalysisResult | None
    overall_risk_level: str
    overall_risk_score: int | None
    evidence: list[dict]
    limitations: list[str]
    recommendations: list[str]
    analysis_status_detail: str | None = None


class FileScanResponse(BaseModel):
    media_type: Literal["file"]
    file_name: str
    file_size_bytes: int
    content_type: FileContentType
    analysis_status: MediaAnalysisStatus
    risk_level: RiskLevel
    risk_score: int | None
    classification: Classification
    evidence: list[EvidenceItem]
    limitations: list[str]
    recommendations: list[str]
    extracted_text: str | None = None
    analysis_status_detail: str | None = None
