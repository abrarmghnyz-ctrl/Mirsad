import asyncio
import logging

import httpx

from backend.app.main import app
from backend.app.services.url_analysis import analyze_url


API_PATH = "/api/v1/analyze/url"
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
    assert result["content_type"] == "url"
    return result


def test_valid_https_and_suspicious_http_urls_return_nine_fields():
    normal = asyncio.run(
        request("POST", API_PATH, json={"url": "https://example.com/path"})
    )
    suspicious = asyncio.run(
        request("POST", API_PATH, json={"url": "http://192.0.2.10/path"})
    )

    normal_result = assert_analysis_response(normal)
    suspicious_result = assert_analysis_response(suspicious)
    assert normal_result["risk_level"] == "low"
    assert normal_result["evidence"] == []
    assert suspicious_result["risk_level"] == "medium"
    assert [item["id"] for item in suspicious_result["evidence"]] == [
        "no-https",
        "ip-host",
    ]


def test_http_and_https_api_requests_preserve_urls_and_return_distinct_evidence(
    monkeypatch,
):
    submitted_urls = [
        "https://support.example.com/security",
        "http://support.example.com/security",
    ]
    received_urls = []

    def capture_url(url):
        received_urls.append(url)
        return analyze_url(url)

    monkeypatch.setattr(
        "backend.app.api.routes.url_analysis.analyze_url",
        capture_url,
    )
    results = [
        assert_analysis_response(
            asyncio.run(request("POST", API_PATH, json={"url": url}))
        )
        for url in submitted_urls
    ]

    assert received_urls == submitted_urls
    assert results[0]["risk_level"] == results[1]["risk_level"] == "low"
    assert results[0]["classification"] == results[1]["classification"] == "no_strong_indicators"
    assert results[0]["risk_score"] == 0
    assert results[1]["risk_score"] == 10
    assert results[0]["evidence"] == []
    assert results[1]["evidence"] == [{
        "id": "no-https",
        "title": "الرابط لا يستخدم HTTPS",
        "explanation": (
            "الاتصال غير مشفر من طرف المستخدم إلى الموقع؛ "
            "وجود HTTPS وحده لا يضمن موثوقية الموقع."
        ),
    }]


def test_syntactically_unsupported_url_returns_insufficient_data():
    response = asyncio.run(
        request("POST", API_PATH, json={"url": "ftp://example.com/path"})
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "insufficient_data"
    assert result["risk_score"] is None
    assert result["classification"] == "insufficient_data"
    assert result["analysis_status"] == "insufficient_data"


def test_ipv6_url_returns_existing_ip_indicator_and_nine_field_contract():
    response = asyncio.run(
        request(
            "POST",
            API_PATH,
            json={"url": "https://[2001:db8::1]:8443/path?query=value#fragment"},
        )
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "medium"
    assert result["risk_score"] == 30
    assert result["classification"] == "potentially_suspicious"
    assert [item["id"] for item in result["evidence"]] == ["ip-host"]


def test_invalid_and_scoped_ipv6_urls_return_insufficient_data():
    for url in (
        "https://[2001:db8:::1]/",
        "https://[fe80::1%25eth0]/",
    ):
        response = asyncio.run(request("POST", API_PATH, json={"url": url}))
        result = assert_analysis_response(response)
        assert result["risk_level"] == "insufficient_data"
        assert result["risk_score"] is None
        assert result["classification"] == "insufficient_data"
        assert result["evidence"] == []


def test_malformed_dotted_and_dotless_hosts_return_insufficient_data():
    for url in (
        "https://example..com",
        "https://.example.com",
        "https://..example.com",
        "https://example.com..",
        "https://example",
        "https://localhost",
    ):
        response = asyncio.run(request("POST", API_PATH, json={"url": url}))
        result = assert_analysis_response(response)
        assert result["risk_level"] == "insufficient_data"
        assert result["risk_score"] is None
        assert result["classification"] == "insufficient_data"
        assert result["analysis_status"] == "insufficient_data"
        assert result["evidence"] == []


def test_valid_trailing_dot_domain_preserves_normalized_result():
    response = asyncio.run(
        request("POST", API_PATH, json={"url": "https://example.com."})
    )

    result = assert_analysis_response(response)
    assert result["risk_level"] == "low"
    assert result["risk_score"] == 0
    assert result["classification"] == "no_strong_indicators"
    assert result["analysis_status"] == "completed"
    assert result["evidence"] == []


def test_url_utf16_boundary_and_surrounding_whitespace():
    prefix = "https://example.com/"
    exactly_2048_units = prefix + ("x" * (2048 - len(prefix)))
    exactly_2048_surrounded = "\t" + exactly_2048_units + "\n"
    raw_long_but_trimmed_valid = (" " * 2049) + "https://example.com/" + (" " * 2049)
    supplementary_boundary = (
        prefix + ("😀" * ((2048 - len(prefix) - 2) // 2)) + "ab"
    )

    for url in (
        exactly_2048_units,
        exactly_2048_surrounded,
        raw_long_but_trimmed_valid,
        supplementary_boundary,
    ):
        response = asyncio.run(request("POST", API_PATH, json={"url": url}))
        result = assert_analysis_response(response)
        assert result["analysis_status"] == "completed"


def test_over_limit_supplementary_url_is_rejected_without_echoing_content():
    submitted_url = "https://example.com/" + ("😀" * 1014) + "a"
    response = asyncio.run(
        request("POST", API_PATH, json={"url": submitted_url})
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request body."}
    assert submitted_url not in response.text


def test_empty_whitespace_missing_non_string_and_extra_fields_are_rejected():
    responses = [
        asyncio.run(request("POST", API_PATH, json={"url": ""})),
        asyncio.run(request("POST", API_PATH, json={"url": " \t\n"})),
        asyncio.run(request("POST", API_PATH, json={})),
        asyncio.run(request("POST", API_PATH, json={"url": 123})),
        asyncio.run(
            request(
                "POST",
                API_PATH,
                json={"url": "https://example.com/", "unexpected": "private-value"},
            )
        ),
    ]

    for response in responses:
        assert response.status_code == 422
        assert response.json() == {"detail": "Invalid request body."}
        assert "private-value" not in response.text


def test_internal_errors_are_generic_and_do_not_log_submitted_url(
    monkeypatch, caplog
):
    marker = "PRIVATE-URL-MARKER-3a8b12"

    def raise_error(_url):
        raise RuntimeError(marker)

    monkeypatch.setattr(
        "backend.app.api.routes.url_analysis.analyze_url",
        raise_error,
    )
    with caplog.at_level(logging.ERROR):
        response = asyncio.run(
            request("POST", API_PATH, json={"url": "https://example.com/"})
        )

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert marker not in response.text
    assert marker not in caplog.text


def test_health_and_text_endpoints_remain_functional():
    health = asyncio.run(request("GET", "/health"))
    text = asyncio.run(
        request(
            "POST",
            "/api/v1/analyze/text",
            json={"text": "A normal English message."},
        )
    )

    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    assert text.status_code == 200
    assert text.json()["content_type"] == "text"
