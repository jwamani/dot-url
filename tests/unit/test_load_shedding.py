"""Tests for refusing requests when too many are in progress."""

import asyncio

import httpx
from starlette.types import Receive, Scope, Send

from src.infrastructure.observability.metrics import Metrics
from src.presentation.middleware.load_shedding import LoadSheddingMiddleware


async def test_extra_requests_are_refused_until_there_is_room() -> None:
    finish = asyncio.Event()

    async def slow_app(scope: Scope, _receive: Receive, send: Send) -> None:
        if scope["path"] == "/slow":
            await finish.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = LoadSheddingMiddleware(slow_app, Metrics().refused, limit=1)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        first = asyncio.create_task(client.get("/slow"))
        await asyncio.sleep(0.01)

        refused = await client.get("/other")
        health = await client.get("/health")
        finish.set()

        assert (await first).status_code == 200
        assert refused.status_code == 503
        assert refused.headers["retry-after"] == "1"
        assert refused.json()["error"]["code"] == "service_unavailable"
        assert health.status_code == 200
        assert (await client.get("/other")).status_code == 200
