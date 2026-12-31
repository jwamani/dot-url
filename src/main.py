import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI

from src.config.logging_conf import setup_logging
from src.container import Container
from src.presentation.api.v1 import auth, link, users
from src.presentation.error_handler import register_exception_handlers

setup_logging()

logger = logging.getLogger(__name__)


container = Container()
container.wire(modules=[auth, link, users])
engine = container.engine()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    logger.info("Application startup complete.")
    yield
    logger.info("Shutting down: Closing database connection...")
    await engine.dispose()


app = FastAPI(lifespan=lifespan)

register_exception_handlers(app)

app.include_router(link.router, prefix="/api")
app.include_router(users.router, prefix="/api")

if __name__ == "__main__":
    uvicorn.run("src.main:app", host="localhost", port=8000, reload=True)
