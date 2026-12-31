from time import perf_counter

from prometheus_client import Gauge, Histogram
from starlette.routing import Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send


class MetricsMiddleware:
    """Time every request.

    Plain ASGI rather than BaseHTTPMiddleware, which adds a task and a queue to each request.
    """

    def __init__(self, app: ASGIApp, duration: Histogram, in_progress: Gauge) -> None:
        self._app = app
        self._duration = duration
        self._in_progress = in_progress

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return

        # Kept if the application fails before it responds.
        status = 500

        async def send_and_note_status(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        started = perf_counter()
        self._in_progress.inc()
        try:
            await self._app(scope, receive, send_and_note_status)
        finally:
            self._in_progress.dec()
            route = scope.get("route")
            # The name, never the path: paths contain short codes, which are unlimited.
            endpoint = route.name if isinstance(route, Route) else "unmatched"
            self._duration.labels(scope["method"], endpoint, status).observe(
                perf_counter() - started
            )
