from time import perf_counter, time_ns

from sqlalchemy import Connection, event
from sqlalchemy.engine.interfaces import DBAPIConnection, DBAPICursor
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.pool import ConnectionPoolEntry, QueuePool

from src.infrastructure.observability.metrics import Metrics
from src.infrastructure.observability.tracing import finished_step

_STARTED = "metrics_query_started"
_OPERATIONS = frozenset({"select", "insert", "update", "delete"})


def _operation(statement: str) -> str:
    word = statement.split(maxsplit=1)[0].lower()
    return word if word in _OPERATIONS else "other"


def observe_queries(engine: AsyncEngine, metrics: Metrics) -> None:
    """Time every statement the engine runs, labelled by kind."""

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _start(
        conn: Connection,
        _cursor: DBAPICursor,
        _statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        conn.info[_STARTED] = perf_counter()

    @event.listens_for(engine.sync_engine, "after_cursor_execute")
    def _finish(
        conn: Connection,
        _cursor: DBAPICursor,
        statement: str,
        _parameters: object,
        _context: object,
        _executemany: bool,
    ) -> None:
        elapsed = perf_counter() - conn.info.pop(_STARTED)
        operation = _operation(statement)
        metrics.db_duration.labels(operation).observe(elapsed)
        now = time_ns()
        finished_step(f"postgres {operation}", now - int(elapsed * 1e9), now)


def observe_pool(engine: AsyncEngine, metrics: Metrics, limit: int) -> None:
    """Report the pool's connections. The numbers are read when Prometheus asks for them."""

    @event.listens_for(engine.sync_engine, "connect")
    def _count(_connection: DBAPIConnection, _record: ConnectionPoolEntry) -> None:
        metrics.db_connections_opened.inc()

    pool = engine.pool
    if not isinstance(pool, QueuePool):
        raise TypeError(f"Cannot count the connections of a {type(pool).__name__}")
    metrics.db_connections.labels("in_use").set_function(pool.checkedout)
    metrics.db_connections.labels("idle").set_function(pool.checkedin)
    metrics.db_connections_limit.set(limit)
