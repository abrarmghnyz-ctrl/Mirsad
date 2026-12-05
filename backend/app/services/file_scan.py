import os
from dataclasses import dataclass

from backend.app.config import (
    DEFAULT_ALLOWED_IMAGE_EXTENSIONS,
    DEFAULT_ALLOWED_TEXT_EXTENSIONS,
    get_backend_settings,
)
from backend.app.models.analysis import (
    EvidenceItem,
    MAX_TEXT_LENGTH,
    trim_ecmascript_whitespace,
    utf16_code_unit_length,
)
from backend.app.services.image_analysis import (
    ImageAnalysisError,
    analyze_image,
)
from backend.app.services.text_analysis import analyze_text


_FILENAME_LIMIT = 255
_UNSAFE_FILENAME_CHARS = frozenset("/\\\u0000-\u001f\u007f-\u009f")


@dataclass(frozen=True)
class FileScanResult:
    file_name: str
    file_size_bytes: int
    content_type: str
    analysis_status: str
    risk_level: str
    risk_score: int | None
    classification: str
    evidence: list[EvidenceItem]
    limitations: list[str]
    recommendations: list[str]
    extracted_text: str | None
    analysis_status_detail: str | None


class FileScanError(RuntimeError):
    pass


class FileTooLargeError(FileScanError):
    pass


class UnsupportedFileError(FileScanError):
    pass


class InvalidFileError(FileScanError):
    pass


class FileConfigurationError(FileScanError):
    pass


def _validate_filename(file_name: str) -> str:
    name = (file_name or "").strip()
    if not name:
        raise InvalidFileError("اسم الملف مطلوب.")
    if len(name) > _FILENAME_LIMIT:
        raise InvalidFileError("اسم الملف طويل جداً.")
    if name in {".", ".."} or name.startswith("."):
        raise InvalidFileError("اسم الملف غير صالح.")
    if any(char in _UNSAFE_FILENAME_CHARS for char in name):
        raise InvalidFileError("اسم الملف يحتوي على أحرف غير صالحة.")
    if name.startswith(" ") or name.endswith(" ") or name.endswith("."):
        raise InvalidFileError("اسم الملف غير صالح.")
    stem = name.rsplit(".", 1)[0] if "." in name else name
    if not stem or stem in {".", ".."}:
        raise InvalidFileError("اسم الملف غير صالح.")
    return name


def _extension(file_name: str) -> str:
    if "." not in file_name:
        return ""
    return file_name.rsplit(".", 1)[-1].lower()


def _content_type_for(extension: str) -> str:
    if extension in DEFAULT_ALLOWED_TEXT_EXTENSIONS:
        return "text"
    if extension in DEFAULT_ALLOWED_IMAGE_EXTENSIONS:
        return "image"
    return "unsupported"


def _decode_text(file_bytes: bytes) -> str | None:
    for encoding in ("utf-8", "utf-8-sig", "windows-1256", "iso-8859-6"):
        try:
            return file_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _from_analysis(analysis) -> dict:
    return {
        "analysis_status": analysis.analysis_status,
        "risk_level": analysis.risk_level,
        "risk_score": analysis.risk_score,
        "classification": analysis.classification,
        "evidence": analysis.evidence,
        "limitations": analysis.limitations,
        "recommendations": analysis.recommendations,
    }


def _insufficient_file_result(
    file_name: str,
    file_size_bytes: int,
    content_type: str,
    explanation: str,
    detail: str | None = None,
) -> FileScanResult:
    return FileScanResult(
        file_name=file_name,
        file_size_bytes=file_size_bytes,
        content_type=content_type,
        analysis_status="insufficient_data",
        risk_level="insufficient_data",
        risk_score=None,
        classification="insufficient_data",
        evidence=[],
        limitations=[explanation],
        recommendations=["تحقق من اكتمال الملف وحاول الفحص مجدداً."],
        extracted_text=None,
        analysis_status_detail=detail,
    )


def scan_file(file_bytes: bytes, file_name: str) -> FileScanResult:
    settings = get_backend_settings()
    name = _validate_filename(file_name)
    extension = _extension(name)
    content_type = _content_type_for(extension)

    if len(file_bytes) > settings.max_file_upload_bytes:
        raise FileTooLargeError("حجم الملف يتجاوز الحد المسموح.")

    if content_type == "unsupported":
        raise UnsupportedFileError("صيغة الملف غير مدعومة للفحص الأمني.")

    if content_type == "text":
        text = _decode_text(file_bytes)
        if text is None:
            return _insufficient_file_result(
                name,
                len(file_bytes),
                "text",
                "تعذر قراءة محتوى الملف النصي باستخدام ترميز مدعوم.",
                detail="Text file could not be decoded.",
            )
        trimmed = trim_ecmascript_whitespace(text)
        if not trimmed:
            return _insufficient_file_result(
                name,
                len(file_bytes),
                "text",
                "الملف النصي فارغ أو يحتوي على مسافات فقط.",
                detail="Text file is empty or whitespace-only.",
            )
        if utf16_code_unit_length(trimmed) > MAX_TEXT_LENGTH:
            return _insufficient_file_result(
                name,
                len(file_bytes),
                "text",
                "تجاوز محتوى الملف النصي الحد المسموح البالغ 5000 حرف.",
                detail="Extracted text exceeds the 5000 UTF-16 code-unit text-analysis limit.",
            )
        analysis = analyze_text(trimmed)
        fields = _from_analysis(analysis)
        return FileScanResult(
            file_name=name,
            file_size_bytes=len(file_bytes),
            content_type="text",
            extracted_text=trimmed if analysis.analysis_status == "completed" else None,
            analysis_status_detail=None,
            **fields,
        )

    if content_type == "image":
        try:
            image_result = analyze_image(file_bytes)
        except ImageAnalysisError as exc:
            raise FileScanError("فشل قراءة محتوى الصورة.") from exc
        except Exception as exc:
            raise FileScanError("فشل قراءة محتوى الصورة.") from exc

        if image_result.text_analysis is not None:
            fields = _from_analysis(image_result.text_analysis)
            return FileScanResult(
                file_name=name,
                file_size_bytes=len(file_bytes),
                content_type="image",
                extracted_text=image_result.extracted_text or None,
                analysis_status_detail=None,
                **fields,
            )
        return _insufficient_file_result(
            name,
            len(file_bytes),
            "image",
            image_result.analysis_status_detail
            or "لم يتم استخراج نص قابل للقراءة من الصورة.",
            detail=image_result.analysis_status_detail,
        )

    return _insufficient_file_result(
        name,
        len(file_bytes),
        content_type,
        "نوع المحتوى غير مدعوم للفحص.",
        detail="Unsupported file content type.",
    )
