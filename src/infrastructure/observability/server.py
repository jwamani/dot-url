from collections.abc import Iterator
from contextlib import contextmanager

from prometheus_client import start_http_server

from src.infrastructure.observability.metrics import Metrics


@contextmanager
def metrics_server(metrics: Metrics, host: str, port: int) -> Iterator[None]:
    """Serve metrics on a port of their own, so the public API never exposes them."""
    server, thread = start_http_server(port, addr=host, registry=metrics.registry)
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
