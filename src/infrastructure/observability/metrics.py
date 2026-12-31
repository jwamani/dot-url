from collections.abc import Iterator
from contextlib import contextmanager
from time import perf_counter

from prometheus_client import CollectorRegistry, Gauge, Histogram, ProcessCollector

# From 0.5 ms, about one local query, to 10 s, far past any acceptable request.
BUCKETS = (0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)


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

    @contextmanager
    def time_db(self, operation: str) -> Iterator[None]:
        started = perf_counter()
        try:
            yield
        finally:
            self.db_duration.labels(operation).observe(perf_counter() - started)
