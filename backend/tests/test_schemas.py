import pytest
from pydantic import ValidationError

from backend.app.models.analysis import (
    AnalysisResponse,
    EvidenceItem,
    TextAnalysisRequest,
    UrlAnalysisRequest,
)
from backend.app.models.health import HealthResponse


def make_analysis_response(**overrides):
    values = {
        "content_type": "text",
        "risk_level": "high",
        "risk_score": 90,
        "confidence": None,
        "classification": "potentially_suspicious",
        "evidence": [
            {
                "id": "credential-request",
                "title": "طلب رمز تحقق",
                "explanation": "تم اكتشاف طلب حسّاس.",
            }
        ],
        "limitations": ["التحليل قائم على قواعد ولا يثبت الاحتيال."],
        "recommendations": ["لا تشارك رمز التحقق."],
        "analysis_status": "completed",
    }
    values.update(overrides)
    return values


def test_health_schema_rejects_invalid_status():
    with pytest.raises(ValidationError):
        HealthResponse(status="down")


def test_text_request_accepts_maximum_length():
    request = TextAnalysisRequest(text="x" * 5000)
    assert len(request.text) == 5000


def test_text_request_validates_trimmed_utf16_length():
    exactly_5000_units = "A" + ("😀" * 2499) + "B"
    exactly_5000_surrounded = "\t" + exactly_5000_units + "\n"
    raw_long_but_trimmed_valid = (" " * 5001) + "A" + (" " * 5001)

    assert TextAnalysisRequest(text=exactly_5000_units).text == exactly_5000_units
    assert TextAnalysisRequest(text=exactly_5000_surrounded).text == exactly_5000_surrounded
    assert TextAnalysisRequest(text=raw_long_but_trimmed_valid).text == raw_long_but_trimmed_valid

    with pytest.raises(ValidationError):
        TextAnalysisRequest(text="A" + ("😀" * 2500))
    with pytest.raises(ValidationError):
        TextAnalysisRequest(text="\t" + ("x" * 5001) + "\n")


def test_url_request_accepts_maximum_length():
    request = UrlAnalysisRequest(url="x" * 2048)
    assert len(request.url) == 2048


def test_url_request_validates_trimmed_utf16_length():
    exactly_2048_units = "https://example.com/" + ("x" * (2048 - len("https://example.com/")))
    exactly_2048_surrounded = "\t" + exactly_2048_units + "\n"
    raw_long_but_trimmed_valid = (" " * 2049) + "https://example.com/" + (" " * 2049)

    assert UrlAnalysisRequest(url=exactly_2048_units).url == exactly_2048_units
    assert UrlAnalysisRequest(url=exactly_2048_surrounded).url == exactly_2048_surrounded
    assert UrlAnalysisRequest(url=raw_long_but_trimmed_valid).url == raw_long_but_trimmed_valid

    supplementary_boundary = (
        "https://example.com/"
        + ("😀" * ((2048 - len("https://example.com/") - 2) // 2))
        + "ab"
    )
    assert len(supplementary_boundary.encode("utf-16-le")) // 2 == 2048
    assert UrlAnalysisRequest(url=supplementary_boundary).url == supplementary_boundary

    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url="https://example.com/" + ("x" * (2049 - len("https://example.com/"))))
    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url="https://example.com/" + ("😀" * 1014) + "a")
    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url="\t" + ("x" * 2049) + "\n")


@pytest.mark.parametrize("text", ["", " ", "\t\n"])
def test_text_request_rejects_empty_or_whitespace(text):
    with pytest.raises(ValidationError):
        TextAnalysisRequest(text=text)


@pytest.mark.parametrize("url", ["", " ", "\t\n"])
def test_url_request_rejects_empty_or_whitespace(url):
    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url=url)


def test_url_request_rejects_unexpected_fields():
    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url="https://example.com/", unexpected="value")


def test_text_and_url_requests_reject_values_over_maximum_length():
    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url="x" * 2049)


def test_completed_response_matches_unified_contract_and_allows_null_confidence():
    result = AnalysisResponse(**make_analysis_response())

    assert result.risk_level == "high"
    assert result.risk_score == 90
    assert result.confidence is None


@pytest.mark.parametrize(
    ("risk_level", "classification", "score"),
    [
        ("low", "no_strong_indicators", 0),
        ("low", "no_strong_indicators", 20),
        ("medium", "potentially_suspicious", 30),
        ("medium", "potentially_suspicious", 50),
        ("high", "potentially_suspicious", 60),
        ("high", "potentially_suspicious", 100),
    ],
)
def test_valid_risk_level_score_boundaries_are_accepted(
    risk_level, classification, score
):
    result = AnalysisResponse(
        **make_analysis_response(
            risk_level=risk_level,
            classification=classification,
            risk_score=score,
        )
    )
    assert result.risk_score == score


@pytest.mark.parametrize(
    ("risk_level", "classification", "score"),
    [
        ("low", "no_strong_indicators", 30),
        ("medium", "potentially_suspicious", 20),
        ("medium", "potentially_suspicious", 60),
        ("high", "potentially_suspicious", 50),
    ],
)
def test_scores_outside_risk_level_range_are_rejected(
    risk_level, classification, score
):
    with pytest.raises(ValidationError):
        AnalysisResponse(
            **make_analysis_response(
                risk_level=risk_level,
                classification=classification,
                risk_score=score,
            )
        )


@pytest.mark.parametrize(
    ("risk_level", "classification", "risk_score", "analysis_status"),
    [
        ("low", "no_strong_indicators", 0, "completed"),
        ("medium", "potentially_suspicious", 30, "completed"),
        ("high", "potentially_suspicious", 60, "completed"),
        ("insufficient_data", "insufficient_data", None, "insufficient_data"),
    ],
)
def test_all_valid_risk_classification_status_combinations_are_accepted(
    risk_level, classification, risk_score, analysis_status
):
    result = AnalysisResponse(
        **make_analysis_response(
            risk_level=risk_level,
            classification=classification,
            risk_score=risk_score,
            analysis_status=analysis_status,
            evidence=[],
        )
    )
    assert result.risk_level == risk_level
    assert result.classification == classification


def test_completed_response_requires_score():
    with pytest.raises(ValidationError):
        AnalysisResponse(**make_analysis_response(risk_score=None))


def test_unknown_risk_level_is_rejected():
    with pytest.raises(ValidationError):
        AnalysisResponse(**make_analysis_response(risk_level="unknown"))


@pytest.mark.parametrize(
    ("risk_level", "classification"),
    [
        ("low", "potentially_suspicious"),
        ("medium", "no_strong_indicators"),
        ("high", "no_strong_indicators"),
        ("high", "insufficient_data"),
    ],
)
def test_inconsistent_classification_and_risk_level_are_rejected(
    risk_level, classification
):
    with pytest.raises(ValidationError):
        AnalysisResponse(
            **make_analysis_response(
                risk_level=risk_level,
                classification=classification,
            )
        )


@pytest.mark.parametrize("field", ["id", "title", "explanation"])
@pytest.mark.parametrize("value", ["", "   "])
def test_evidence_rejects_empty_or_whitespace_text(field, value):
    evidence = {
        "id": "indicator",
        "title": "Indicator",
        "explanation": "An explanation.",
    }
    evidence[field] = value
    with pytest.raises(ValidationError):
        EvidenceItem(**evidence)


def test_insufficient_data_requires_null_risk_score():
    result = AnalysisResponse(
        **make_analysis_response(
            risk_level="insufficient_data",
            risk_score=None,
            classification="insufficient_data",
            analysis_status="insufficient_data",
            evidence=[],
        )
    )
    assert result.risk_score is None

    with pytest.raises(ValidationError):
        AnalysisResponse(
            **make_analysis_response(
                risk_level="insufficient_data",
                risk_score=0,
                classification="insufficient_data",
                analysis_status="insufficient_data",
                evidence=[],
            )
        )


@pytest.mark.parametrize(
    ("risk_level", "classification", "risk_score", "analysis_status"),
    [
        ("high", "potentially_suspicious", 60, "insufficient_data"),
        ("insufficient_data", "insufficient_data", None, "completed"),
        ("insufficient_data", "potentially_suspicious", None, "insufficient_data"),
        ("insufficient_data", "insufficient_data", 0, "insufficient_data"),
        ("high", "insufficient_data", 60, "completed"),
    ],
)
def test_invalid_status_combinations_are_rejected(
    risk_level, classification, risk_score, analysis_status
):
    with pytest.raises(ValidationError):
        AnalysisResponse(
            **make_analysis_response(
                risk_level=risk_level,
                classification=classification,
                risk_score=risk_score,
                analysis_status=analysis_status,
                evidence=[],
            )
        )


@pytest.mark.parametrize("confidence", [0.0, 1.0])
def test_confidence_accepts_valid_boundaries(confidence):
    result = AnalysisResponse(
        **make_analysis_response(confidence=confidence)
    )
    assert result.confidence == confidence


@pytest.mark.parametrize("confidence", [-0.01, 1.01])
def test_confidence_rejects_values_outside_zero_to_one(confidence):
    with pytest.raises(ValidationError):
        AnalysisResponse(**make_analysis_response(confidence=confidence))


def test_invalid_field_types_are_rejected():
    with pytest.raises(ValidationError):
        TextAnalysisRequest(text=123)
    with pytest.raises(ValidationError):
        UrlAnalysisRequest(url=123)
    with pytest.raises(ValidationError):
        AnalysisResponse(**make_analysis_response(risk_score="90"))
    with pytest.raises(ValidationError):
        AnalysisResponse(**make_analysis_response(confidence="0.8"))
    with pytest.raises(ValidationError):
        AnalysisResponse(**make_analysis_response(evidence=[{"id": 5, "title": "x", "explanation": "y"}]))


def test_insufficient_data_response_matches_contract():
    result = AnalysisResponse(
        content_type="url",
        risk_level="insufficient_data",
        risk_score=None,
        confidence=None,
        classification="insufficient_data",
        evidence=[],
        limitations=["صيغة الرابط غير صالحة."],
        recommendations=["أدخل رابطاً صالحاً قبل إعادة التحليل."],
        analysis_status="insufficient_data",
    )

    assert result.risk_score is None
    assert result.analysis_status == "insufficient_data"
