import asyncio

import httpx

from backend.app.main import app


async def request_health():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://test",
    ) as client:
        return await client.get("/health")


def test_health_endpoint_returns_ok():
    response = asyncio.run(request_health())

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {"status": "ok"}
