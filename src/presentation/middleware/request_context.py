import logging
from random import random
from time import perf_counter
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.context import Context
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.config.logging_conf import request_id

logger = logging.getLogger(__name__)
_tracer = trace.get_tracer("dot-url")

SLOW_SECONDS = 1.0


class RequestContextMiddleware:
    """Give each request an id, sometimes a trace, and a log line if something went wrong.

    Normal requests are not logged: the metrics count them, at a fraction of the cost.
    """

    def __init__(self, app: ASGIApp, traces_share: float) -> None:
        self._app = app
        self._traces_share = traces_share

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        # Never taken from the request: a visitor could make up ids, or have everything traced.
        current = uuid4().hex
        # Not reset afterwards. Each request has a context of its own, and uvicorn still logs an
        # unhandled error after we return.
        request_id.set(current)
        # Decided here and not by OpenTelemetry, which does part of the work for a trace even if
        # it is not going to be kept.
        if random() >= self._traces_share:  # noqa: S311  # Nobody gains from guessing it.
            await self._handle(scope, receive, send, current, None)
            return
        with _tracer.start_as_current_span(scope["method"], context=Context()) as span:
            await self._handle(scope, receive, send, current, span)

    async def _handle(
        self, scope: Scope, receive: Receive, send: Send, current: str, span: trace.Span | None
    ) -> None:
        status = 500
        id_header = (b"x-request-id", current.encode())

        async def send_with_id(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [*message.get("headers", ()), id_header]
            await send(message)

        started = perf_counter()
        try:
            await self._app(scope, receive, send_with_id)
        finally:
            seconds = perf_counter() - started
            # A refusal is no surprise, and there can be thousands per second. They are counted.
            failed = status >= 500 and status != 503
            if span is not None or failed or seconds > SLOW_SECONDS:
                route = scope.get("route")
                # The name and not the path, which contains the code of someone's link.
                endpoint = route.name if isinstance(route, Route) else "unmatched"
                details = {"endpoint": endpoint, "status": status, "seconds": round(seconds, 3)}
                if span is not None:
                    span.update_name(f"{scope['method']} {endpoint}")
                    span.set_attributes({"request_id": current, "http.status_code": status})
                    details["trace_id"] = f"{span.get_span_context().trace_id:032x}"
                if failed or seconds > SLOW_SECONDS:
                    logger.warning("Request failed" if failed else "Slow request", extra=details)
