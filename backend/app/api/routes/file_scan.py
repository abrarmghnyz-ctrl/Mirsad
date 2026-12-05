from fastapi import APIRouter, File, HTTPException, UploadFile

from backend.app.config import get_backend_settings
from backend.app.models.media import FileScanResponse
from backend.app.services.file_scan import (
    FileConfigurationError,
    FileScanError,
    FileTooLargeError,
    InvalidFileError,
    UnsupportedFileError,
    scan_file,
)


router = APIRouter(prefix="/api/v1/analyze", tags=["analysis"])


def _exception_chain(error: BaseException):
    current: BaseException | None = error
    while current is not None:
        yield current
        current = current.__cause__


def _map_file_error(error: FileScanError) -> HTTPException:
    chain = tuple(_exception_chain(error))

    if any(isinstance(item, FileTooLargeError) for item in chain):
        return HTTPException(status_code=413, detail="File upload is too large.")
    if any(isinstance(item, UnsupportedFileError) for item in chain):
        return HTTPException(status_code=415, detail="File format is not supported.")
    if any(isinstance(item, InvalidFileError) for item in chain):
        return HTTPException(status_code=422, detail="File is invalid.")
    if any(isinstance(item, FileConfigurationError) for item in chain):
        return HTTPException(status_code=500, detail="File analysis service is unavailable.")

    return HTTPException(status_code=500, detail="File analysis failed.")


@router.post("/file", response_model=FileScanResponse)
async def post_file_analysis(file: UploadFile = File(...)) -> FileScanResponse:
    settings = get_backend_settings()
    chunks = []
    received = 0

    try:
        while True:
            chunk = await file.read(64 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if received > settings.max_file_upload_bytes:
                raise HTTPException(status_code=413, detail="File upload is too large.")
            chunks.append(chunk)
    except HTTPException:
        raise
    except Exception:
        raise
    finally:
        await file.close()

    file_bytes = b"".join(chunks)
    original_name = file.filename or ""

    try:
        result = scan_file(file_bytes, original_name)
    except FileScanError as exc:
        raise _map_file_error(exc)
    except Exception:
        raise HTTPException(status_code=500, detail="File analysis failed.")

    return FileScanResponse(
        media_type="file",
        file_name=result.file_name,
        file_size_bytes=result.file_size_bytes,
        content_type=result.content_type,
        analysis_status=result.analysis_status,
        risk_level=result.risk_level,
        risk_score=result.risk_score,
        classification=result.classification,
        evidence=result.evidence,
        limitations=result.limitations,
        recommendations=result.recommendations,
        extracted_text=result.extracted_text,
        analysis_status_detail=result.analysis_status_detail,
    )
