import asyncio
import logging

import httpx

from backend.app.main import app


API_PATH = "/api/v1/analyze/text"
RESPONSE_FIELDS = {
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


async def request(method: str, path: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.request(method, path, **kwargs)


def assert_analysis_response(response: httpx.Response) -> dict:
    assert response.status_code == 200
    result = response.json()
    assert set(result) == RESPONSE_FIELDS
    assert result["content_type"] == "text"
    return result


def test_arabic_message_returns_nine_field_analysis_response():
    response = asyncio.run(
        request(
            "POST",
            API_PATH,
            json={"text": "البنك: أرسل رمز التحقق فوراً."},
        )
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "high"
    assert result["risk_score"] == 70
    assert result["confidence"] is None
    assert [item["id"] for item in result["evidence"]] == [
        "credential-request",
        "urgency",
        "impersonation",
    ]
    assert result["analysis_status"] == "completed"


def test_english_message_returns_analysis_response():
    response = asyncio.run(
        request(
            "POST",
            API_PATH,
            json={
                "text": (
                    "Urgent: verify your account immediately and send your "
                    "verification code."
                )
            },
        )
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "medium"
    assert result["risk_score"] == 50
    assert [item["id"] for item in result["evidence"]] == [
        "credential-request",
        "urgency",
    ]


def test_normal_message_returns_low_risk_result():
    response = asyncio.run(
        request(
            "POST",
            API_PATH,
            json={"text": "تذكير بموعد الاجتماع غداً."},
        )
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "low"
    assert result["risk_score"] == 0
    assert result["classification"] == "no_strong_indicators"
    assert result["evidence"] == []


def test_text_at_maximum_request_length_is_accepted():
    text = ("the " * 1249) + "the."
    assert len(text) == 5000
    response = asyncio.run(
        request("POST", API_PATH, json={"text": text})
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "low"
    assert result["risk_score"] == 0


def test_utf16_boundaries_and_trimmed_request_length():
    exactly_5000_units = "A" + ("😀" * 2499) + "B"
    exactly_5000_surrounded = "\t" + exactly_5000_units + "\n"
    raw_long_but_trimmed_valid = (" " * 5001) + "Reminder" + (" " * 5001)

    for text in (
        exactly_5000_units,
        exactly_5000_surrounded,
        raw_long_but_trimmed_valid,
    ):
        response = asyncio.run(request("POST", API_PATH, json={"text": text}))
        result = assert_analysis_response(response)
        assert result["analysis_status"] == "completed"
        assert set(result) == RESPONSE_FIELDS

    over_5000_units = "A" + ("😀" * 2500)
    response = asyncio.run(
        request("POST", API_PATH, json={"text": over_5000_units})
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request body."}
    assert over_5000_units not in response.text


def test_unsupported_text_returns_insufficient_data():
    for text in ("🔐🔥", "؟؟؟", "؟؛،", "!?.,—"):
        response = asyncio.run(
            request("POST", API_PATH, json={"text": text})
        )

        result = assert_analysis_response(response)
        assert result["risk_level"] == "insufficient_data"
        assert result["risk_score"] is None
        assert result["classification"] == "insufficient_data"
        assert result["analysis_status"] == "insufficient_data"


def test_empty_and_whitespace_text_are_rejected_without_echoing_input():
    for text in ("", " \t\n"):
        response = asyncio.run(request("POST", API_PATH, json={"text": text}))
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid request body."}
        if text:
            assert text not in response.text


def test_non_string_text_is_rejected_without_echoing_input():
    response = asyncio.run(request("POST", API_PATH, json={"text": 12345}))

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request body."}
    assert "12345" not in response.text


def test_overlong_text_is_rejected_without_echoing_input():
    submitted_text = "sensitive-marker-" + ("x" * 5000)
    response = asyncio.run(
        request("POST", API_PATH, json={"text": submitted_text})
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request body."}
    assert submitted_text not in response.text
    assert "sensitive-marker" not in response.text


def test_missing_text_and_extra_fields_are_rejected():
    missing = asyncio.run(request("POST", API_PATH, json={}))
    extra = asyncio.run(
        request(
            "POST",
            API_PATH,
            json={"text": "A valid message.", "unexpected": "value"},
        )
    )
    invalid_structure = asyncio.run(request("POST", API_PATH, json=["not", "an object"]))

    assert missing.status_code == 422
    assert extra.status_code == 422
    assert invalid_structure.status_code == 422
    assert missing.json() == {"detail": "Invalid request body."}
    assert extra.json() == {"detail": "Invalid request body."}
    assert invalid_structure.json() == {"detail": "Invalid request body."}


def test_malformed_json_is_rejected_without_echoing_body():
    submitted_body = '{"text":"private message"'
    response = asyncio.run(
        request(
            "POST",
            API_PATH,
            content=submitted_body,
            headers={"content-type": "application/json"},
        )
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request body."}
    assert "private message" not in response.text


def test_unexpected_error_is_logged_without_sensitive_details(monkeypatch, caplog):
    sensitive_marker = "SENSITIVE-REQUEST-MARKER-7f38c9"

    def raise_internal_error(_text):
        raise RuntimeError(sensitive_marker)

    monkeypatch.setattr(
        "backend.app.api.routes.text_analysis.analyze_text",
        raise_internal_error,
    )
    with caplog.at_level(logging.ERROR):
        response = asyncio.run(
            request("POST", API_PATH, json={"text": "Valid message."})
        )

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert sensitive_marker not in caplog.text
    assert "Unhandled Mirsad API exception" in caplog.text
    assert sensitive_marker not in response.text


def test_health_endpoint_remains_available():
    response = asyncio.run(request("GET", "/health"))

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
