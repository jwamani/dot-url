"""Writes queued clicks to the database. Run with: python -m src.worker"""

import asyncio
import logging
import os
import signal
import socket
from contextlib import suppress
from time import monotonic

from redis.exceptions import RedisError
from sqlalchemy.exc import SQLAlchemyError

from src.application.click_writer import ClickWriter
from src.config.logging_conf import setup_logging
from src.container import Container
from src.domain.exceptions.limit_exceptions import ServiceUnavailableError
from src.infrastructure.cache.connection import create_redis
from src.infrastructure.clicks.partitions import ClickPartitions
from src.infrastructure.clicks.redis_click_consumer import BATCH_SIZE, RedisClickConsumer
from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.observability.server import metrics_server
from src.infrastructure.observability.tracing import tracing

logger = logging.getLogger(__name__)

# Longer than the time that a read waits for new clicks.
REDIS_TIMEOUT_SECONDS = 5.0
# A pause after a small batch lets clicks collect, for a few larger writes instead of many
# small ones. It is also about how far the totals lag behind.
COLLECT_SECONDS = 0.2
RETRY_SECONDS = 1.0
MAINTENANCE_SECONDS = 3600.0
MAINTENANCE_RETRY_SECONDS = 60.0
# A batch that is stopped has to start again, so give it plenty of time.
QUERY_TIMEOUT_SECONDS = 30.0


async def maintain(partitions: ClickPartitions) -> float:
    """Look after the partitions, and return how many seconds later to do it again."""
    try:
        await partitions.maintain()
    except (SQLAlchemyError, OSError):
        # No reason to stop writing clicks: there are partitions for months to come.
        logger.exception("Could not maintain the partitions")
        return MAINTENANCE_RETRY_SECONDS
    return MAINTENANCE_SECONDS


async def write_until_stopped(
    writer: ClickWriter,
    consumer: RedisClickConsumer,
    partitions: ClickPartitions,
    metrics: Metrics,
    stop: asyncio.Event,
) -> None:
    async def pause(seconds: float) -> None:
        with suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), seconds)

    ready = False
    next_maintenance = 0.0
    while not stop.is_set():
        try:
            if not ready:
                await consumer.prepare()
                next_maintenance = 0.0
                ready = True
            if monotonic() >= next_maintenance:
                next_maintenance = monotonic() + await maintain(partitions)
            written = await writer.write_batch()
            metrics.clicks_written.inc(written)
            metrics.click_queue_length.set(await consumer.queue_length())
        except (RedisError, SQLAlchemyError, ServiceUnavailableError, OSError):
            # Nothing is lost: unacknowledged clicks are read again. Preparing again matters
            # when Redis restarted empty, because the consumer group is gone too.
            logger.exception("Could not write clicks, trying again in %s s", RETRY_SECONDS)
            ready = False
            await pause(RETRY_SECONDS)
            continue
        if 0 < written < BATCH_SIZE:
            await pause(COLLECT_SECONDS)


async def main() -> None:
    container = Container()
    container.query_timeout.override(QUERY_TIMEOUT_SECONDS)
    settings, metrics = container.config(), container.metrics()
    setup_logging(as_json=settings.environment == "production")
    redis = create_redis(settings.redis_url, timeout=REDIS_TIMEOUT_SECONDS)
    consumer = RedisClickConsumer(redis, name=f"{socket.gethostname()}-{os.getpid()}")
    writer = ClickWriter(consumer, container.uow)

    stop = asyncio.Event()
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(signal_number, stop.set)

    with (
        metrics_server(metrics, settings.metrics_host, settings.worker_metrics_port),
        tracing("dot-url worker", settings.traces_url),
    ):
        logger.info("Click worker started.")
        await write_until_stopped(writer, consumer, container.click_partitions(), metrics, stop)
    await redis.aclose()
    await container.engine().dispose()
    logger.info("Click worker stopped.")


if __name__ == "__main__":
    asyncio.run(main())
