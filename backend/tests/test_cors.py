import asyncio

import httpx

from backend.app.main import app


APPROVED_ORIGIN = "http://127.0.0.1:5500"
UNAPPROVED_ORIGIN = "http://localhost:5500"
API_PATH = "/api/v1/analyze/text"


async def request(method: str, path: str, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.request(method, path, **kwargs)


def test_approved_origin_post_preflight_has_required_cors_headers():
    response = asyncio.run(
        request(
            "OPTIONS",
            API_PATH,
            headers={
                "Origin": APPROVED_ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == APPROVED_ORIGIN
    allowed_methods = {
        method.strip()
        for method in response.headers["access-control-allow-methods"].split(",")
    }
    assert {"POST", "OPTIONS"}.issubset(allowed_methods)
    allowed_headers = {
        header.strip().lower()
        for header in response.headers["access-control-allow-headers"].split(",")
    }
    assert "content-type" in allowed_headers
    assert "access-control-allow-credentials" not in response.headers


def test_unapproved_origin_preflight_is_not_granted_access():
    response = asyncio.run(
        request(
            "OPTIONS",
            API_PATH,
            headers={
                "Origin": UNAPPROVED_ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Content-Type",
            },
        )
    )

    assert "access-control-allow-origin" not in response.headers


def test_application_http_500_includes_approved_origin_cors_header(monkeypatch):
    def raise_internal_error(_text):
        raise RuntimeError("private internal details")

    monkeypatch.setattr(
        "backend.app.api.routes.text_analysis.analyze_text",
        raise_internal_error,
    )
    response = asyncio.run(
        request(
            "POST",
            API_PATH,
            headers={"Origin": APPROVED_ORIGIN},
            json={"text": "A valid message."},
        )
    )

    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == APPROVED_ORIGIN
    assert response.json() == {"detail": "Internal server error."}
