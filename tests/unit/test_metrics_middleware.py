"""Tests for the HTTP metrics."""

import httpx
import pytest
from fastapi import FastAPI

from src.infrastructure.observability.metrics import Metrics
from src.presentation.metrics_middleware import MetricsMiddleware


@pytest.mark.parametrize(
    ("path", "endpoint", "status"),
    [("/items/42", "read_item", "200"), ("/boom", "boom", "500"), ("/nowhere", "unmatched", "404")],
)
async def test_requests_are_labelled_by_endpoint(path: str, endpoint: str, status: str) -> None:
    metrics = Metrics()
    app = FastAPI()
    app.add_middleware(
        MetricsMiddleware, duration=metrics.http_duration, in_progress=metrics.http_in_progress
    )

    @app.get("/items/{item_id}")
    async def read_item(item_id: int) -> int:
        assert metrics.registry.get_sample_value("http_requests_in_progress") == 1
        return item_id

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        await client.get(path)

    labels = {"method": "GET", "endpoint": endpoint, "status": status}
    count = metrics.registry.get_sample_value("http_request_duration_seconds_count", labels)
    assert count == 1
    assert metrics.registry.get_sample_value("http_requests_in_progress") == 0
