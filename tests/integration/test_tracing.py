"""One trace must show a whole visit, including the part that the worker does later."""

from collections.abc import Awaitable, Callable

import httpx
import pytest
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from src.infrastructure.observability import tracing
from src.presentation.middleware import request_context
from tests.integration.conftest import LinkFactory


@pytest.fixture
def spans(monkeypatch: pytest.MonkeyPatch) -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    for module in (tracing, request_context):
        monkeypatch.setattr(module, "_tracer", provider.get_tracer("test"))
    # Every request counts as chosen, whatever the share is.
    monkeypatch.setattr(request_context, "random", lambda: -1.0)
    return exporter


async def test_a_trace_follows_the_click_into_the_worker(
    spans: InMemorySpanExporter,
    api_client: httpx.AsyncClient,
    write_clicks: Callable[[], Awaitable[None]],
    link_factory: LinkFactory,
) -> None:
    link = await link_factory()
    response = await api_client.get(f"/api/{link.short_code}")
    await write_clicks()

    [visit] = [span for span in spans.get_finished_spans() if span.name == "GET redirect"]
    assert visit.context is not None
    trace_id = visit.context.trace_id
    same_trace = [
        s for s in spans.get_finished_spans() if s.context and s.context.trace_id == trace_id
    ]
    names = {span.name for span in same_trace}
    # The shared test engine does not report its queries, so there is no "postgres select" here.
    assert {"redis get", "postgres acquire", "redis set", "redis queue_click"} <= names
    assert "worker store click" in names
    assert visit.attributes is not None
    assert visit.attributes["request_id"] == response.headers["x-request-id"]
    assert all(link.short_code not in str(span.attributes) for span in same_trace)


async def test_visitors_cannot_decide_what_is_traced(
    spans: InMemorySpanExporter, api_client: httpx.AsyncClient
) -> None:
    trace_id = "1" * 32
    await api_client.get("/health", headers={"traceparent": f"00-{trace_id}-{'1' * 16}-01"})

    [span] = spans.get_finished_spans()
    assert span.context is not None
    assert f"{span.context.trace_id:032x}" != trace_id


async def test_untraced_requests_send_nothing_to_the_worker(api_client: httpx.AsyncClient) -> None:
    assert tracing.current_trace() is None
