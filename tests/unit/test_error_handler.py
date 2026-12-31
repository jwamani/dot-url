"""Tests for the API error responses."""

import httpx
from fastapi import FastAPI

from src.presentation.error_handler import register_exception_handlers


async def test_unexpected_errors_do_not_leak_their_cause() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("SELECT secret FROM users")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/boom")

    assert resp.status_code == 500
    assert resp.json()["error"]["code"] == "internal_server_error"
    assert "secret" not in resp.text
