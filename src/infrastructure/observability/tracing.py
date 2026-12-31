"""Traces: what one request did, step by step, across the API and the worker.

Without a place to send them (TRACES_URL), OpenTelemetry's own do-nothing versions are used.
"""

from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_tracer = trace.get_tracer("dot-url")
_propagator = TraceContextTextMapPropagator()


@contextmanager
def tracing(service: str, url: str) -> Iterator[None]:
    """Send traces to the given address until the program ends."""
    if not url:
        yield
        return
    provider = TracerProvider(
        resource=Resource.create({"service.name": service}),
    )
    # Sends from a thread of its own, and drops spans rather than letting them pile up.
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(f"{url}/v1/traces", timeout=5)))
    trace.set_tracer_provider(provider)
    try:
        yield
    finally:
        provider.shutdown()


def is_traced() -> bool:
    return trace.get_current_span().is_recording()


def step(name: str) -> AbstractContextManager[object]:
    """Record one step of the current trace."""
    return _tracer.start_as_current_span(name)


def finished_step(name: str, started_ns: int, ended_ns: int) -> None:
    """Record a step that was timed by someone else."""
    if is_traced():
        _tracer.start_span(name, start_time=started_ns).end(ended_ns)


def current_trace() -> str | None:
    """Describe the current trace, so that another program can continue it."""
    if not is_traced():
        return None
    carrier: dict[str, str] = {}
    _propagator.inject(carrier)
    return carrier["traceparent"]


def continue_trace(name: str, parent: str, started_ns: int, attributes: dict[str, int]) -> None:
    """Add a step that just ended to a trace that began in another program."""
    context = _propagator.extract({"traceparent": parent})
    # Something unreadable would start a new trace instead, which nobody could find.
    if trace.get_current_span(context).get_span_context().is_valid:
        _tracer.start_span(name, context, start_time=started_ns, attributes=attributes).end()
