import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException

from backend.app.main import app
from backend.app.models.analysis import AnalysisResponse
from backend.app.services.image_analysis import (
    ImageAnalysisError,
    ImageAnalysisResult,
)
from backend.app.services.image_validation import (
    InvalidImageError,
    OversizedImageError,
    UnsupportedImageFormatError,
)
from backend.app.services.image_ocr import TesseractUnavailableError
from backend.app.api.routes.image_analysis import post_image_analysis


API_PATH = "/api/v1/analyze/media/image"


async def request(path: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.post(path, **kwargs)


def test_successful_image_upload(monkeypatch):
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

    def fake_analyze_image(image_bytes):
        assert image_bytes == b"valid-png-content"
        return ImageAnalysisResult(
            media_type="image",
            analysis_status="completed",
            ocr_status="completed",
            extracted_text="Hello",
            text_analysis=text_result,
        )

    monkeypatch.setattr(
        "backend.app.services.image_analysis.analyze_image",
        fake_analyze_image,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("image.png", b"valid-png-content", "image/png")},
        )
    )

    assert response.status_code == 200
    assert response.json()["media_type"] == "image"
    assert response.json()["analysis_status"] == "completed"
    assert response.json()["ocr_status"] == "completed"
    assert response.json()["extracted_text"] == "Hello"
    assert response.json()["text_analysis"]["content_type"] == "text"
    assert response.json()["analysis_status_detail"] is None


def test_invalid_image_returns_safe_error(monkeypatch):
    def fake_analyze_image(_image_bytes):
        raise ImageAnalysisError("Image validation failed.") from InvalidImageError(
            "decoder detail"
        )

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("bad.png", b"not-an-image", "image/png")},
        )
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Image content is invalid."}
    assert "decoder detail" not in response.text


def test_oversized_upload_returns_safe_error(monkeypatch):
    def should_not_run(_image_bytes):
        raise AssertionError("analyze_image should not run")

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        should_not_run,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.get_backend_settings",
        lambda: SimpleNamespace(max_image_upload_bytes=4),
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("large.png", b"12345", "application/octet-stream")},
        )
    )

    assert response.status_code == 413
    assert response.json() == {"detail": "Image upload is too large."}


def test_oversized_validation_result_returns_safe_error(monkeypatch):
    def fake_analyze_image(_image_bytes):
        raise ImageAnalysisError("Image validation failed.") from OversizedImageError(
            "pixel detail"
        )

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("large.png", b"1234", "image/png")},
        )
    )

    assert response.status_code == 413
    assert "pixel detail" not in response.text


def test_ocr_failure_returns_safe_error(monkeypatch):
    def fake_analyze_image(_image_bytes):
        raise ImageAnalysisError("Image OCR failed.")

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("ocr.png", b"valid-image", "image/png")},
        )
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "Image OCR processing failed."}


def test_empty_ocr_text_returns_insufficient_data(monkeypatch):
    def fake_analyze_image(_image_bytes):
        return ImageAnalysisResult(
            media_type="image",
            analysis_status="insufficient_data",
            ocr_status="no_text",
            extracted_text="",
            text_analysis=None,
        )

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("blank.png", b"blank", "image/png")},
        )
    )

    assert response.status_code == 200
    assert response.json()["ocr_status"] == "no_text"
    assert response.json()["analysis_status"] == "insufficient_data"
    assert response.json()["extracted_text"] == ""
    assert response.json()["text_analysis"] is None
    assert response.json()["analysis_status_detail"] == (
        "No meaningful text was extracted from the image."
    )


def test_overlong_ocr_text_is_preserved_without_analysis(monkeypatch):
    extracted_text = "A" + ("😀" * 2500)

    def fake_analyze_image(_image_bytes):
        return ImageAnalysisResult(
            media_type="image",
            analysis_status="insufficient_data",
            ocr_status="completed",
            extracted_text=extracted_text,
            text_analysis=None,
        )

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("long.png", b"long", "image/png")},
        )
    )

    assert response.status_code == 200
    assert response.json()["extracted_text"] == extracted_text
    assert response.json()["analysis_status"] == "insufficient_data"
    assert response.json()["ocr_status"] == "completed"
    assert response.json()["text_analysis"] is None
    assert response.json()["analysis_status_detail"] == (
        "Extracted text exceeds the 5000 UTF-16 code-unit text-analysis limit."
    )


def test_unsupported_image_format_returns_safe_error(monkeypatch):
    def fake_analyze_image(_image_bytes):
        raise ImageAnalysisError("Image validation failed.") from UnsupportedImageFormatError(
            "HEIF details"
        )

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("photo.heic", b"heic", "image/heic")},
        )
    )

    assert response.status_code == 415
    assert response.json() == {"detail": "Image format is not supported."}
    assert "HEIF" not in response.text


def test_tesseract_unavailable_returns_safe_error(monkeypatch):
    def fake_analyze_image(_image_bytes):
        raise ImageAnalysisError("Image OCR failed.") from TesseractUnavailableError(
            "C:\\private\\tesseract.exe"
        )

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        fake_analyze_image,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("ocr.png", b"image", "image/png")},
        )
    )

    assert response.status_code == 500
    assert response.json() == {"detail": "Image OCR processing failed."}
    assert "tesseract.exe" not in response.text


def test_missing_content_length_still_enforces_upload_limit(monkeypatch):
    class OversizedUpload:
        def __init__(self):
            self.closed = False
            self.first = True

        async def read(self, _size):
            if self.first:
                self.first = False
                return b"12345"
            return b""

        async def close(self):
            self.closed = True

    upload = OversizedUpload()
    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.get_backend_settings",
        lambda: SimpleNamespace(max_image_upload_bytes=4),
    )
    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        lambda _bytes: pytest.fail("oversized upload reached analyze_image"),
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(post_image_analysis(upload))

    assert exc_info.value.status_code == 413
    assert exc_info.value.detail == "Image upload is too large."
    assert upload.closed is True


def test_uploaded_file_is_closed_after_success(monkeypatch):
    state = {"closed": False}

    class ClosingUpload:
        async def read(self, _size):
            return b""

        async def close(self):
            state["closed"] = True

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        lambda _bytes: ImageAnalysisResult(
            media_type="image",
            analysis_status="insufficient_data",
            ocr_status="no_text",
            extracted_text="",
            text_analysis=None,
        ),
    )

    result = asyncio.run(post_image_analysis(ClosingUpload()))

    assert state["closed"] is True
    assert result.ocr_status == "no_text"


def test_uploaded_file_is_closed_after_failure(monkeypatch):
    state = {"closed": False}

    class ClosingUpload:
        async def read(self, _size):
            return b""

        async def close(self):
            state["closed"] = True

    monkeypatch.setattr(
        "backend.app.api.routes.image_analysis.analyze_image",
        lambda _bytes: (_ for _ in ()).throw(RuntimeError("sensitive internal detail")),
    )

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(post_image_analysis(ClosingUpload()))

    assert state["closed"] is True
    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "Image OCR processing failed."
    assert "sensitive internal detail" not in str(exc_info.value)
