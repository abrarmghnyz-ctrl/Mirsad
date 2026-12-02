from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.app.config import get_backend_settings
from backend.app.models.analysis import MAX_TEXT_LENGTH, utf16_code_unit_length
from backend.app.models.media import ImageAnalysisResponse
from backend.app.services.image_analysis import (
    ImageAnalysisError,
    analyze_image,
)
from backend.app.services.image_validation import (
    ImageConfigurationError,
    InvalidImageError,
    OversizedImageError,
    UnsupportedImageFormatError,
)


router = APIRouter(prefix="/api/v1/analyze/media", tags=["analysis"])


def _exception_chain(error: BaseException):
    current: BaseException | None = error
    while current is not None:
        yield current
        current = current.__cause__


def _map_image_error(error: ImageAnalysisError) -> HTTPException:
    chain = tuple(_exception_chain(error))

    if any(isinstance(item, OversizedImageError) for item in chain):
        return HTTPException(status_code=413, detail="Image upload is too large.")
    if any(isinstance(item, UnsupportedImageFormatError) for item in chain):
        return HTTPException(status_code=415, detail="Image format is not supported.")
    if any(isinstance(item, InvalidImageError) for item in chain):
        return HTTPException(status_code=422, detail="Image content is invalid.")
    if any(isinstance(item, ImageConfigurationError) for item in chain):
        return HTTPException(status_code=500, detail="Image analysis service is unavailable.")

    return HTTPException(status_code=500, detail="Image OCR processing failed.")


def _analysis_status_detail(result) -> str | None:
    if result.ocr_status == "no_text":
        return "No meaningful text was extracted from the image."
    if utf16_code_unit_length(result.extracted_text) > MAX_TEXT_LENGTH:
        return "Extracted text exceeds the 5000 UTF-16 code-unit text-analysis limit."
    return None


@router.post("/image", response_model=ImageAnalysisResponse)
async def post_image_analysis(file: UploadFile = File(...)) -> ImageAnalysisResponse:
    settings = get_backend_settings()
    chunks = []
    received = 0

    try:
        while True:
            chunk = await file.read(64 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > settings.max_image_upload_bytes:
                raise HTTPException(status_code=413, detail="Image upload is too large.")
            chunks.append(chunk)

        image_bytes = b"".join(chunks)
    finally:
        await file.close()

    try:
        result = analyze_image(image_bytes)
    except ImageAnalysisError as exc:
        raise _map_image_error(exc)
    except Exception:
        raise HTTPException(status_code=500, detail="Image OCR processing failed.")

    return ImageAnalysisResponse(
        media_type=result.media_type,
        analysis_status=result.analysis_status,
        ocr_status=result.ocr_status,
        extracted_text=result.extracted_text,
        text_analysis=result.text_analysis,
        analysis_status_detail=_analysis_status_detail(result),
    )
