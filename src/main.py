import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from src.config.logging_conf import setup_logging
from src.container import Container
from src.infrastructure.observability.server import metrics_server
from src.infrastructure.observability.tracing import tracing
from src.presentation.api.v1 import auth, limits, link, users
from src.presentation.error_handler import register_exception_handlers
from src.presentation.health import router as health_router
from src.presentation.middleware.load_shedding import LoadSheddingMiddleware
from src.presentation.metrics_middleware import MetricsMiddleware
from src.presentation.middleware.request_context import RequestContextMiddleware

logger = logging.getLogger(__name__)


container = Container()
settings = container.config()
setup_logging(as_json=settings.environment == "production")
container.wire(modules=[auth, limits, link, users])
engine = container.engine()
metrics = container.metrics()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    with (
        metrics_server(metrics, settings.metrics_host, settings.metrics_port),
        tracing("dot-url api", settings.traces_url),
    ):
        logger.info("Application startup complete.")
        yield
    logger.info("Shutting down: Closing database and cache connections...")
    await container.redis().aclose()
    await engine.dispose()


app = FastAPI(lifespan=lifespan)

register_exception_handlers(app)
app.add_middleware(LoadSheddingMiddleware, refused=metrics.refused)
# Added later, so they run earlier and also see the refusals.
app.add_middleware(
    MetricsMiddleware, duration=metrics.http_duration, in_progress=metrics.http_in_progress
)

app.add_middleware(
    RequestContextMiddleware, traces_share=settings.traces_share if settings.traces_url else 0
)

app.include_router(health_router)
app.include_router(link.router, prefix="/api")
app.include_router(users.router, prefix="/api")

if __name__ == "__main__":
    uvicorn.run("src.main:app", host="localhost", port=8000, reload=True)
