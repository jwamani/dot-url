"""Visit a running stack all the time, and show every second whether visitors notice anything.

    make visitors                                   until you press Ctrl+C
    python deploy/visitors.py make stack-update     while this command runs

Nothing is retried here, so every failure is one that a visitor would have seen. It leaves one user
and one link behind.
"""

import asyncio
import sys
import time
from collections import Counter
from contextlib import suppress
from uuid import uuid4

import httpx

BASE_URL = "http://127.0.0.1:8080"
TARGET = "https://example.com/visitors"
VISITORS = 20
WRITERS = 10
PAUSE_SECONDS = 0.02


class Results:
    """Counts answers, and keeps the slowest since the last report."""

    def __init__(self) -> None:
        self.good: Counter[str] = Counter()
        self.failures: Counter[str] = Counter()
        self.slowest = 0.0
        self._second_slowest = 0.0

    def add(self, kind: str, problem: str | None, seconds: float) -> None:
        if problem is None:
            self.good[kind] += 1
        else:
            self.failures[f"{kind}: {problem}"] += 1
        self.slowest = max(self.slowest, seconds)
        self._second_slowest = max(self._second_slowest, seconds)

    def take_slowest(self) -> float:
        slowest, self._second_slowest = self._second_slowest, 0.0
        return slowest


async def prepare(client: httpx.AsyncClient) -> str:
    account = {"email": f"visitors-{uuid4().hex}@example.com", "password": uuid4().hex}
    user = await client.post("/api/users", json=account)
    if user.status_code == 429:
        raise SystemExit("Too many signups from this address (see SIGNUPS_PER_HOUR).")
    user.raise_for_status()
    owner = {"Authorization": f"Bearer {user.json()['api_key']}"}
    link = await client.post("/api/link", json={"original_url": TARGET}, headers=owner)
    link.raise_for_status()
    code: str = link.json()["short_code"]
    return code


async def keep_asking(
    client: httpx.AsyncClient, results: Results, kind: str, request: httpx.Request, expected: int
) -> None:
    while True:
        started = time.perf_counter()
        problem = None
        try:
            response = await client.send(request)
            if response.status_code != expected:
                problem = str(response.status_code)
        except httpx.HTTPError as error:
            problem = type(error).__name__
        results.add(kind, problem, time.perf_counter() - started)
        await asyncio.sleep(PAUSE_SECONDS)


async def report(results: Results) -> None:
    print(f"{'time':8} {'visits/s':>9} {'writes/s':>9} {'failed':>7} {'slowest':>9}", flush=True)
    good, failed = Counter(results.good), 0
    while True:
        await asyncio.sleep(1)
        now, now_failed = Counter(results.good), results.failures.total()
        warning = "  <-- FAILED" if now_failed > failed else ""
        print(
            f"{time.strftime('%H:%M:%S')} {now['visit'] - good['visit']:9} "
            f"{now['write'] - good['write']:9} {now_failed - failed:7} "
            f"{results.take_slowest() * 1000:6.0f} ms{warning}",
            flush=True,
        )
        good, failed = now, now_failed


async def main(command: list[str]) -> int:
    results = Results()
    limits = httpx.Limits(max_connections=VISITORS + WRITERS)
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=10, limits=limits) as client:
        visit = client.build_request("GET", f"/api/{await prepare(client)}")
        # Without a key, so it is refused with 401 and stores nothing. What matters is that it is a
        # POST: the proxy must not repeat one that may have arrived, unlike a visit.
        write = client.build_request("POST", "/api/link", json={"original_url": TARGET})
        tasks = [asyncio.create_task(report(results))]
        for count, kind, request, expected in (
            (VISITORS, "visit", visit, 302),
            (WRITERS, "write", write, 401),
        ):
            tasks += [
                asyncio.create_task(keep_asking(client, results, kind, request, expected))
                for _ in range(count)
            ]
        exit_code = 0
        try:
            if command:
                await asyncio.sleep(2)
                process = await asyncio.create_subprocess_exec(*command)
                exit_code = await process.wait()
                await asyncio.sleep(3)
            else:
                await asyncio.Event().wait()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            print(
                f"\nAnswered: {results.good['visit']} visits and {results.good['write']} writes. "
                f"Failed: {results.failures.total()} {dict(results.failures) or ''}\n"
                f"Slowest answer: {results.slowest * 1000:.0f} ms"
            )
    return exit_code or (1 if results.failures else 0)


if __name__ == "__main__":
    with suppress(KeyboardInterrupt):
        sys.exit(asyncio.run(main(sys.argv[1:])))
