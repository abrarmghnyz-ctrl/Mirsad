from dataclasses import dataclass

from backend.app.models.analysis import (
    AnalysisResponse,
    MAX_TEXT_LENGTH,
    utf16_code_unit_length,
)
from backend.app.services.image_ocr import extract_text_from_image
from backend.app.services.image_validation import decode_and_validate_image
from backend.app.services.text_analysis import analyze_text


@dataclass(frozen=True)
class ImageAnalysisResult:
    media_type: str
    analysis_status: str
    ocr_status: str
    extracted_text: str
    text_analysis: AnalysisResponse | None


class ImageAnalysisError(RuntimeError):
    pass


def analyze_image(image_bytes: bytes) -> ImageAnalysisResult:
    try:
        image = decode_and_validate_image(image_bytes)
    except Exception as exc:
        raise ImageAnalysisError("Image validation failed.") from exc

    try:
        extracted_text = extract_text_from_image(image)
    except Exception as exc:
        raise ImageAnalysisError("Image OCR failed.") from exc
    finally:
        image.close()

    if not extracted_text or not extracted_text.strip():
        return ImageAnalysisResult(
            media_type="image",
            analysis_status="insufficient_data",
            ocr_status="no_text",
            extracted_text=extracted_text,
            text_analysis=None,
        )

    if utf16_code_unit_length(extracted_text) > MAX_TEXT_LENGTH:
        return ImageAnalysisResult(
            media_type="image",
            analysis_status="insufficient_data",
            ocr_status="completed",
            extracted_text=extracted_text,
            text_analysis=None,
        )

    return ImageAnalysisResult(
        media_type="image",
        analysis_status="completed",
        ocr_status="completed",
        extracted_text=extracted_text,
        text_analysis=analyze_text(extracted_text),
    )
