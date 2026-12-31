from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from time import perf_counter

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, ProcessCollector

from src.infrastructure.observability.tracing import is_traced, step

# From 0.5 ms, about one local query, to 10 s, far past any acceptable request.
BUCKETS = (0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)


@contextmanager
def _timed(histogram: Histogram, operation: str, system: str) -> Iterator[None]:
    started = perf_counter()
    try:
        # Most requests are not traced, and should not pay for it.
        if is_traced():
            with step(f"{system} {operation}"):
                yield
        else:
            yield
    finally:
        histogram.labels(operation).observe(perf_counter() - started)


class Metrics:
    """Every metric the application reports. docs/metrics.md explains how to read them.

    Label values must come from small fixed sets. A label holding a short code or a user id
    would create a new time series for each one, without limit.
    """

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)
        self.http_duration = Histogram(
            "http_request_duration_seconds",
            "Time to handle a request, by endpoint",
            ["method", "endpoint", "status"],
            buckets=BUCKETS,
            registry=self.registry,
        )
        self.http_in_progress = Gauge(
            "http_requests_in_progress",
            "Requests being handled right now",
            registry=self.registry,
        )
        self.db_duration = Histogram(
            "db_operation_duration_seconds",
            "Time spent waiting for a database operation",
            ["operation"],
            buckets=BUCKETS,
            registry=self.registry,
        )
        self.db_connections = Gauge(
            "db_pool_connections",
            "Open database connections, by state",
            ["state"],
            registry=self.registry,
        )
        self.db_connections_limit = Gauge(
            "db_pool_connections_limit",
            "Most connections the pool will open",
            registry=self.registry,
        )

        self.db_connections_opened = Counter(
            "db_connections_opened",
            "Connections opened to the database; each one costs a slow login",
            registry=self.registry,
        )
        self.cache_duration = Histogram(
            "cache_operation_duration_seconds",
            "Time spent waiting for the cache",
            ["operation"],
            buckets=BUCKETS,
            registry=self.registry,
        )
        self.cache_lookups = Counter(
            "cache_lookups",
            "Cache lookups, by result: hit, hit_missing, miss, error or skipped",
            ["result"],
            registry=self.registry,
        )

        self.refused = Counter(
            "requests_refused",
            "Work refused to protect the service, by the limit that was reached",
            ["reason"],
            registry=self.registry,
        )
        self.clicks_queued = Counter(
            "clicks_queued",
            "Clicks offered to the queue, by result: queued, full, error or skipped",
            ["result"],
            registry=self.registry,
        )
        self.clicks_written = Counter(
            "clicks_written",
            "Clicks that the worker took from the queue and stored",
            registry=self.registry,
        )
        self.click_queue_length = Gauge(
            "click_queue_length",
            "Clicks waiting to be stored, as last seen by the worker",
            registry=self.registry,
        )

    def time_db(self, operation: str) -> AbstractContextManager[None]:
        return _timed(self.db_duration, operation, "postgres")

    def time_cache(self, operation: str) -> AbstractContextManager[None]:
        return _timed(self.cache_duration, operation, "redis")
