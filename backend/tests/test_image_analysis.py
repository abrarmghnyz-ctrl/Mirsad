from types import SimpleNamespace

import pytest
from PIL import Image

from backend.app.models.analysis import AnalysisResponse
from backend.app.services.image_analysis import (
    ImageAnalysisError,
    analyze_image,
)


def set_dependencies(monkeypatch, extracted_text="Valid OCR text"):
    image = Image.new("RGB", (10, 10), "white")
    calls = {"validate": 0, "ocr": 0, "analyze": 0}

    def validate(_image_bytes):
        calls["validate"] += 1
        return image

    def ocr(received_image):
        calls["ocr"] += 1
        assert received_image is image
        return extracted_text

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

    def analyze(text):
        calls["analyze"] += 1
        analyze.received_text = text
        return text_result

    monkeypatch.setattr(
        "backend.app.services.image_analysis.decode_and_validate_image",
        validate,
    )
    monkeypatch.setattr(
        "backend.app.services.image_analysis.extract_text_from_image",
        ocr,
    )
    monkeypatch.setattr(
        "backend.app.services.image_analysis.analyze_text",
        analyze,
    )

    return calls, analyze, text_result


def test_valid_text_calls_analyze_text_exactly_once(monkeypatch):
    calls, analyze, text_result = set_dependencies(
        monkeypatch,
        extracted_text="Urgent: send the verification code.",
    )

    result = analyze_image(b"valid-image")

    assert calls == {"validate": 1, "ocr": 1, "analyze": 1}
    assert analyze.received_text == "Urgent: send the verification code."
    assert result.media_type == "image"
    assert result.analysis_status == "completed"
    assert result.ocr_status == "completed"
    assert result.extracted_text == "Urgent: send the verification code."
    assert result.text_analysis is text_result


@pytest.mark.parametrize("extracted_text", ["", "   ", "\t\r\n"])
def test_empty_or_whitespace_text_skips_text_analysis(monkeypatch, extracted_text):
    calls, analyze, _text_result = set_dependencies(
        monkeypatch,
        extracted_text=extracted_text,
    )

    result = analyze_image(b"valid-image")

    assert calls == {"validate": 1, "ocr": 1, "analyze": 0}
    assert not hasattr(analyze, "received_text")
    assert result.media_type == "image"
    assert result.analysis_status == "insufficient_data"
    assert result.ocr_status == "no_text"
    assert result.extracted_text == extracted_text
    assert result.text_analysis is None


def test_overlong_utf16_text_is_preserved_without_analysis(monkeypatch):
    extracted_text = "A" + ("😀" * 2500)
    assert len(extracted_text.encode("utf-16-le")) // 2 == 5001
    calls, analyze, _text_result = set_dependencies(
        monkeypatch,
        extracted_text=extracted_text,
    )

    result = analyze_image(b"valid-image")

    assert calls == {"validate": 1, "ocr": 1, "analyze": 0}
    assert not hasattr(analyze, "received_text")
    assert result.media_type == "image"
    assert result.analysis_status == "insufficient_data"
    assert result.ocr_status == "completed"
    assert result.extracted_text == extracted_text
    assert len(result.extracted_text.encode("utf-16-le")) // 2 == 5001
    assert result.text_analysis is None


def test_validation_error_is_distinct_from_ocr_error(monkeypatch):
    monkeypatch.setattr(
        "backend.app.services.image_analysis.decode_and_validate_image",
        lambda _bytes: (_ for _ in ()).throw(ValueError("bad image")),
    )

    with pytest.raises(ImageAnalysisError, match="Image validation failed"):
        analyze_image(b"invalid-image")


def test_ocr_error_is_distinct_from_validation_error(monkeypatch):
    image = Image.new("RGB", (10, 10), "white")
    monkeypatch.setattr(
        "backend.app.services.image_analysis.decode_and_validate_image",
        lambda _bytes: image,
    )
    monkeypatch.setattr(
        "backend.app.services.image_analysis.extract_text_from_image",
        lambda _image: (_ for _ in ()).throw(RuntimeError("ocr failure")),
    )
    monkeypatch.setattr(
        "backend.app.services.image_analysis.analyze_text",
        lambda _text: pytest.fail("text analysis should not be called"),
    )

    with pytest.raises(ImageAnalysisError, match="Image OCR failed"):
        analyze_image(b"ocr-failure")


def test_existing_text_analysis_response_is_unchanged(monkeypatch):
    calls, _analyze, text_result = set_dependencies(
        monkeypatch,
        extracted_text="Reminder",
    )

    result = analyze_image(b"valid-image")

    assert calls["analyze"] == 1
    assert set(text_result.model_dump()) == {
        "content_type",
        "risk_level",
        "risk_score",
        "confidence",
        "classification",
        "evidence",
        "limitations",
        "recommendations",
        "analysis_status",
    }
    assert result.text_analysis is text_result
