from prometheus_client import Counter
from starlette.types import ASGIApp, Receive, Scope, Send

from src.presentation.error_handler import error_response

# Per process. Everyone in progress shares one CPU core, so more of them only means that each
# waits longer: at 2,000 requests per second, 100 in progress already wait 50 ms.
MAX_IN_PROGRESS = 100


class LoadSheddingMiddleware:
    """Refuse requests at once when too many are in progress.

    Saying no costs almost nothing. Accepting everything makes everyone wait, until clients give
    up and the work done for them was for nothing.
    """

    def __init__(self, app: ASGIApp, refused: Counter, limit: int = MAX_IN_PROGRESS) -> None:
        self._app = app
        self._refused = refused.labels("too_many_requests")
        self._limit = limit
        self._in_progress = 0
        self._refusal = error_response(
            status_code=503,
            code="service_unavailable",
            message="The service is busy. Please try again shortly.",
            headers={"Retry-After": "1"},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # A busy process is still healthy.
        if scope["type"] != "http" or scope["path"] == "/health":
            await self._app(scope, receive, send)
            return
        if self._in_progress >= self._limit:
            self._refused.inc()
            await self._refusal(scope, receive, send)
            return
        self._in_progress += 1
        try:
            await self._app(scope, receive, send)
        finally:
            self._in_progress -= 1
