"""Tests for request ids and for which requests are logged."""

import logging

import httpx
import pytest
from fastapi import FastAPI

from src.presentation.middleware import request_context
from src.presentation.middleware.request_context import RequestContextMiddleware


def _client() -> httpx.AsyncClient:
    app = FastAPI()
    app.add_middleware(RequestContextMiddleware, traces_share=0)

    @app.get("/fine/{code}")
    async def fine(code: str) -> str:
        return code

    @app.get("/broken/{code}")
    async def broken(code: str) -> None:
        raise RuntimeError

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url="http://test")


async def test_ids_are_unique_and_not_taken_from_the_visitor() -> None:
    async with _client() as client:
        ids = {
            (await client.get("/fine/x", headers={"X-Request-ID": "mine"})).headers["x-request-id"]
            for _ in range(3)
        }

    assert len(ids) == 3
    assert "mine" not in ids


async def test_failures_are_logged_without_the_code(caplog: pytest.LogCaptureFixture) -> None:
    async with _client() as client:
        await client.get("/fine/secret")
        await client.get("/broken/secret")

    [record] = [r for r in caplog.records if r.name == request_context.__name__]
    assert vars(record)["endpoint"] == "broken"
    assert vars(record)["status"] == 500
    assert "secret" not in str(vars(record))


async def test_slow_requests_are_logged(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(request_context, "SLOW_SECONDS", 0)
    with caplog.at_level(logging.WARNING):
        async with _client() as client:
            await client.get("/fine/x")

    assert "Slow request" in caplog.messages
