"""Measure redirect throughput, and check that the answers and click counts are right.

Runs one uvicorn worker against a disposable Postgres container. Requires Docker and wrk.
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
from pathlib import Path

import httpx
from prometheus_client.parser import text_string_to_metric_families
from pydantic import BaseModel
from sqlalchemy import Engine, create_engine, text
from testcontainers.community.postgres import PostgresContainer

LINKS = 100_000
CONNECTIONS = 50
SECONDS = 10
PORT = 8765
METRICS_PORT = 9465  # Not the default, so that a development server can keep running.
BASE_URL = f"http://127.0.0.1:{PORT}"
SCRIPT = Path(__file__).with_suffix(".lua")
# (name, first link, last link); the ranges are disjoint so each starts with no clicks.
WORKLOADS = (("spread", 2, LINKS), ("one hot link", 1, 1))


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


def read_metrics() -> dict[str, float]:
    """Read the running totals, keyed by sample name and the label that matters here."""
    totals: dict[str, float] = defaultdict(float)
    page = httpx.get(f"http://127.0.0.1:{METRICS_PORT}/metrics", timeout=5).text
    for family in text_string_to_metric_families(page):
        for sample in family.samples:
            label = sample.labels.get("operation") or sample.labels.get("endpoint") or ""
            if sample.name.endswith(("_sum", "_count", "cpu_seconds_total")):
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
    for operation in ("acquire", "select", "update", "commit"):
        average = spent[f"db_operation_duration_seconds_sum:{operation}"] / requests * 1000
        rest -= average
        rows.append(f"| {operation} | {average:.1f} ms | {average / total:.0%} |")
    rows.append(f"| everything else | {rest:.1f} ms | {rest / total:.0%} |")
    return "\n".join(rows)


def main() -> int:
    failures = 0
    with PostgresContainer("postgres:18-alpine", driver="asyncpg") as postgres:
        env = {name: value for name, value in os.environ.items() if name.lower() != "db_url"}
        env["DB_URL"] = postgres.get_connection_url()
        env["METRICS_PORT"] = str(METRICS_PORT)
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env, check=True)
        engine = create_engine(postgres.get_connection_url(driver="psycopg2"))
        seed(engine)

        breakdowns: list[str] = []
        print("| Workload | Requests/s | p50 | p99 | Failures | Clicks recorded |")
        print("| --- | --- | --- | --- | --- | --- |")
        with running_app(env):
            for name, first, last in WORKLOADS:
                before = count_clicks(engine)
                metrics_before = read_metrics()
                result = run_wrk(first, last)
                metrics_after = read_metrics()
                spent = {key: metrics_after[key] - metrics_before[key] for key in metrics_after}
                breakdowns.append(describe(name, spent, result.seconds))
                time.sleep(1)  # Let requests that were in flight when wrk stopped finish.
                clicks = count_clicks(engine) - before
                failures += result.failures
                print(
                    f"| {name} | {result.requests / result.seconds:.0f} "
                    f"| {result.p50_ms:.0f} ms | {result.p99_ms:.0f} ms | {result.failures} "
                    f"| {clicks} of {result.requests} |",
                    flush=True,
                )
        engine.dispose()
    print(*breakdowns, sep="\n")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
