"""Measure redirect throughput, and check that the answers and click counts are right.

Runs one uvicorn worker against a disposable Postgres and Redis containers. Requires Docker and wrk.
Exits with an error if any response was not the expected redirect.
"""

import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from prometheus_client.parser import text_string_to_metric_families
from pydantic import BaseModel
from sqlalchemy import Engine, create_engine, text
from testcontainers.community.postgres import PostgresContainer
from testcontainers.community.redis import RedisContainer

LINKS = 100_000
CONNECTIONS = 50
SECONDS = 10
PORT = 8765
WORKER_METRICS_PORT = 9467
METRICS_PORT = 9465  # Not the default, so that a development server can keep running.
BASE_URL = f"http://127.0.0.1:{PORT}"
CACHE = ("get", "set", "queue_click")
DATABASE = ("acquire", "select", "update", "commit")
LABELS = ("operation", "endpoint", "result")
SCRIPT = Path(__file__).with_suffix(".lua")
# (name, first link, last link). The ranges are disjoint, so each starts uncached. The first has
# far more links than requests: nearly every one is new, the worst case for a cache.
WORKLOADS = (
    ("spread", 1002, LINKS),
    ("1,000 popular links", 2, 1001),
    ("one hot link", 1, 1),
)


@dataclass(frozen=True)
class Services:
    env: dict[str, str]
    engine: Engine
    postgres: PostgresContainer
    redis: RedisContainer


class Result(BaseModel):
    requests: int
    seconds: float
    p50_ms: float
    p99_ms: float
    failures: int


def seed(engine: Engine) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO short_links (id, short_code, original_url) "
                "SELECT gen_random_uuid(), 'c' || n, 'https://example.com/' || n "
                "FROM generate_series(1, :links) AS n"
            ),
            {"links": LINKS},
        )
        conn.execute(text("ANALYZE short_links"))


def count_clicks(engine: Engine) -> int:
    with engine.connect() as conn:
        return int(conn.execute(text("SELECT sum(click_count) FROM short_links")).scalar_one())


@contextmanager
def running_app(env: dict[str, str]) -> Iterator[None]:
    command = [sys.executable, "-m", "uvicorn", "src.main:app", "--port", str(PORT)]
    process = subprocess.Popen([*command, "--no-access-log", "--log-level", "warning"], env=env)
    try:
        wait_until_ready(process)
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


@contextmanager
def running_worker(env: dict[str, str]) -> Iterator[None]:
    process = subprocess.Popen([sys.executable, "-m", "src.worker"], env=env)
    try:
        yield
    finally:
        process.terminate()
        process.wait(timeout=10)


def wait_for_clicks(engine: Engine, expected: int) -> float:
    """Wait until the worker has caught up, and return how long that took."""
    started = time.monotonic()
    while count_clicks(engine) < expected and time.monotonic() - started < 30:
        time.sleep(0.1)
    waited = time.monotonic() - started
    time.sleep(1)  # Requests that were in flight when wrk stopped arrive a little later.
    return waited


def wait_until_ready(process: subprocess.Popen[bytes]) -> None:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        # Also catches a port that another program already holds.
        if process.poll() is not None:
            raise RuntimeError("The application stopped during startup")
        try:
            httpx.get(f"{BASE_URL}/openapi.json", timeout=1).raise_for_status()
        except httpx.TransportError:
            time.sleep(0.1)
        else:
            return
    raise TimeoutError("The application did not start in time")


def run_wrk(first: int, last: int) -> Result:
    command = ["wrk", "-t4", f"-c{CONNECTIONS}", f"-d{SECONDS}s", "-s", str(SCRIPT), BASE_URL]
    output = subprocess.run(
        [*command, "--", str(first), str(last)],
        check=True,
        capture_output=True,
        text=True,
        timeout=SECONDS + 15,
    ).stdout
    line = next(line for line in output.splitlines() if line.startswith("RESULT "))
    return Result.model_validate(json.loads(line.removeprefix("RESULT ")))


def read_metrics(port: int = METRICS_PORT) -> dict[str, float]:
    """Read the running totals, keyed by sample name and the label that matters here."""
    totals: dict[str, float] = defaultdict(float)
    page = httpx.get(f"http://127.0.0.1:{port}/metrics", timeout=5).text
    for family in text_string_to_metric_families(page):
        for sample in family.samples:
            label = next((sample.labels[name] for name in LABELS if name in sample.labels), "")
            if sample.name.endswith(("_sum", "_count", "_total")):
                totals[f"{sample.name}:{label}"] += sample.value
    return totals


def describe(name: str, spent: dict[str, float], seconds: float) -> str:
    """Show where the average redirect spent its time."""
    requests = spent["http_request_duration_seconds_count:redirect"]
    total = spent["http_request_duration_seconds_sum:redirect"] / requests * 1000
    cpu = spent["process_cpu_seconds_total:"] / seconds
    rows = [f"\n{name}: {total:.1f} ms in the application, using {cpu:.0%} of one CPU core\n"]
    rows += ["| Step | Average | Share |", "| --- | --- | --- |"]
    rest = total
    steps = [(f"cache {name}", f"cache_operation_duration_seconds_sum:{name}") for name in CACHE]
    steps += [(name, f"db_operation_duration_seconds_sum:{name}") for name in DATABASE]
    for step, metric in steps:
        average = spent[metric] / requests * 1000
        rest -= average
        rows.append(f"| {step} | {average:.1f} ms | {average / total:.0%} |")
    rows.append(f"| everything else | {rest:.1f} ms | {rest / total:.0%} |")
    results = {key: count for key, count in spent.items() if key.startswith("cache_lookups_total")}
    if lookups := sum(results.values()):
        shares = [f"{key.split(':')[1]} {count / lookups:.0%}" for key, count in results.items()]
        rows.append(f"\nCache lookups: {', '.join(shares)}")
    return "\n".join(rows)


@contextmanager
def disposable_services() -> Iterator[Services]:
    """Start and fill a Postgres and a Redis, and give the settings that point at them."""
    # Bounded like in production. When full it drops cached links, which expire, but never the
    # click queue, which does not.
    cache = RedisContainer("redis:8-alpine").with_command(
        "redis-server --maxmemory 64mb --maxmemory-policy volatile-lru"
    )
    with PostgresContainer("postgres:18-alpine", driver="asyncpg") as postgres, cache:
        replaced = {"db_url", "redis_url"}
        env = {name: value for name, value in os.environ.items() if name.lower() not in replaced}
        env["DB_URL"] = postgres.get_connection_url()
        redis_address = f"{cache.get_container_host_ip()}:{cache.get_exposed_port(6379)}"
        env["REDIS_URL"] = f"redis://{redis_address}/0"
        env["METRICS_PORT"] = str(METRICS_PORT)
        env["WORKER_METRICS_PORT"] = str(WORKER_METRICS_PORT)
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
        engine = create_engine(postgres.get_connection_url(driver="psycopg2"))
        seed(engine)
        yield Services(env, engine, postgres, cache)
        engine.dispose()


def main() -> int:
    failures = 0
    with disposable_services() as services:
        env, engine = services.env, services.engine
        breakdowns: list[str] = []
        print("| Workload | Requests/s | p50 | p99 | Failures | Clicks recorded |")
        print("| --- | --- | --- | --- | --- | --- |")
        with running_app(env), running_worker(env):
            for name, first, last in WORKLOADS:
                before = count_clicks(engine)
                metrics_before = read_metrics()
                result = run_wrk(first, last)
                metrics_after = read_metrics()
                spent = defaultdict(
                    float,
                    {key: value - metrics_before[key] for key, value in metrics_after.items()},
                )
                breakdowns.append(describe(name, spent, result.seconds))
                waited = wait_for_clicks(engine, before + result.requests)
                clicks = count_clicks(engine) - before
                failures += result.failures
                worker_cpu = read_metrics(WORKER_METRICS_PORT)["process_cpu_seconds_total:"]
                breakdowns.append(f"Worker CPU since it started: {worker_cpu:.1f} s")
                print(
                    f"| {name} | {result.requests / result.seconds:.0f} "
                    f"| {result.p50_ms:.0f} ms | {result.p99_ms:.0f} ms | {result.failures} "
                    f"| {clicks} of {result.requests}, {waited:.1f} s later |",
                    flush=True,
                )
    print(*breakdowns, sep="\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
