import asyncio
from types import SimpleNamespace

import httpx
import pytest

from backend.app.main import app
from backend.app.models.media import FileScanResponse
from backend.app.services.file_scan import (
    FileScanError,
    FileTooLargeError,
    InvalidFileError,
    UnsupportedFileError,
    scan_file,
)
from backend.app.api.routes.file_scan import post_file_analysis

API_PATH = "/api/v1/analyze/file"


async def request(path: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.post(path, **kwargs)


class Upload:
    def __init__(self, filename, content, content_type="text/plain"):
        self.closed = False
        self.filename = filename
        self.content_type = content_type
        self._content = content
        self._read = False

    async def read(self, _size):
        if self._read:
            return b""
        self._read = True
        return self._content

    async def close(self):
        self.closed = True


def test_successful_text_file_upload(monkeypatch):
    def fake_scan_file(file_bytes, file_name):
        assert file_bytes == "مرحبا هذا ملف نصي آمن.".encode("utf-8")
        assert file_name == "note.txt"
        return FileScanResponse(
            media_type="file",
            file_name="note.txt",
            file_size_bytes=len(file_bytes),
            content_type="text",
            analysis_status="completed",
            risk_level="low",
            risk_score=0,
            classification="no_strong_indicators",
            evidence=[],
            limitations=["rule-based limitation"],
            recommendations=["verify independently"],
            extracted_text="مرحبا هذا ملف نصي آمن.",
            analysis_status_detail=None,
        )

    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.scan_file",
        fake_scan_file,
    )

    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("note.txt", "مرحبا هذا ملف نصي آمن.".encode("utf-8"), "text/plain")},
        )
    )

    assert response.status_code == 200
    body = response.json()
    assert body["media_type"] == "file"
    assert body["file_name"] == "note.txt"
    assert body["content_type"] == "text"
    assert body["analysis_status"] == "completed"
    assert body["risk_level"] == "low"
    assert body["risk_score"] == 0


def test_unsupported_extension_returns_safe_error():
    response = asyncio.run(
        request(
            API_PATH,
            files={"file": ("script.exe", b"MZ executable", "application/octet-stream")},
        )
    )

    assert response.status_code == 415
    assert response.json() == {"detail": "File format is not supported."}


def test_oversized_upload_returns_safe_error(monkeypatch):
    def should_not_run(_file_bytes, _file_name):
        raise AssertionError("scan_file should not run for oversized upload")

    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.scan_file",
        should_not_run,
    )
    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.get_backend_settings",
        lambda: SimpleNamespace(max_file_upload_bytes=4),
    )

    response = asyncio.run(
        request(API_PATH, files={"file": ("large.txt", b"12345", "text/plain")})
    )

    assert response.status_code == 413
    assert response.json() == {"detail": "File upload is too large."}


def test_invalid_filename_returns_safe_error():
    response = asyncio.run(
        request(API_PATH, files={"file": ("../evil.txt", b"data", "text/plain")})
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "File is invalid."}


def test_scan_error_mapped_to_safe_error(monkeypatch):
    def fake_scan_file(_file_bytes, _file_name):
        raise FileScanError("analysis failed.") from InvalidFileError("bad name")

    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.scan_file",
        fake_scan_file,
    )

    response = asyncio.run(
        request(API_PATH, files={"file": ("bad.txt", b"data", "text/plain")})
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "File is invalid."}
    assert "bad name" not in response.text


def test_unexpected_error_returns_safe_error(monkeypatch):
    def fake_scan_file(_file_bytes, _file_name):
        raise RuntimeError("sensitive internal detail")

    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.scan_file",
        fake_scan_file,
    )

    with pytest.raises(Exception) as exc_info:
        asyncio.run(post_file_analysis(Upload("note.txt", b"data")))

    assert exc_info.value.status_code == 500
    assert exc_info.value.detail == "File analysis failed."
    assert "sensitive internal detail" not in str(exc_info.value)


def test_uploaded_file_is_closed_after_success(monkeypatch):
    def fake_scan_file(_file_bytes, _file_name):
        return FileScanResponse(
            media_type="file",
            file_name="note.txt",
            file_size_bytes=0,
            content_type="text",
            analysis_status="insufficient_data",
            risk_level="insufficient_data",
            risk_score=None,
            classification="insufficient_data",
            evidence=[],
            limitations=["file is empty"],
            recommendations=["try again"],
            extracted_text=None,
            analysis_status_detail="empty",
        )

    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.scan_file",
        fake_scan_file,
    )

    upload = Upload("note.txt", b"")
    result = asyncio.run(post_file_analysis(upload))

    assert upload.closed is True
    assert result.analysis_status == "insufficient_data"


def test_uploaded_file_is_closed_after_failure(monkeypatch):
    def fake_scan_file(_file_bytes, _file_name):
        raise FileTooLargeError("too big")

    monkeypatch.setattr(
        "backend.app.api.routes.file_scan.scan_file",
        fake_scan_file,
    )

    upload = Upload("note.txt", b"")
    with pytest.raises(Exception) as exc_info:
        asyncio.run(post_file_analysis(upload))

    assert upload.closed is True
    assert exc_info.value.status_code == 413
    assert exc_info.value.detail == "File upload is too large."
