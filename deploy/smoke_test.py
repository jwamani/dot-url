"""Check a running stack from the outside: sign up, shorten, visit, and see the visits counted.

Run with: make stack-test. It leaves one user and one link behind.
"""

import sys
import time
from uuid import uuid4

import httpx

VISITS = 20
TARGET = "https://example.com/smoke-test"


def main(base_url: str) -> None:
    with httpx.Client(base_url=base_url, timeout=10) as client:
        email = f"smoke-{uuid4().hex}@example.com"
        user = client.post("/api/users", json={"email": email, "password": uuid4().hex})
        if user.status_code == 429:
            raise SystemExit("Too many signups from this address (see SIGNUPS_PER_HOUR).")
        user.raise_for_status()
        owner = {"Authorization": f"Bearer {user.json()['api_key']}"}

        link = client.post("/api/link", json={"original_url": TARGET}, headers=owner)
        link.raise_for_status()
        code = link.json()["short_code"]

        for _ in range(VISITS):
            visit = client.get(f"/api/{code}")
            if (visit.status_code, visit.headers.get("location")) != (302, TARGET):
                raise SystemExit(f"Wrong redirect: {visit.status_code} {visit.headers}")

        listed = client.get("/api/link", headers=owner)
        listed.raise_for_status()
        if [item["short_code"] for item in listed.json()["links"]] != [code]:
            raise SystemExit(f"Wrong list of links: {listed.text}")

        # The worker counts them a moment later.
        clicks, deadline = 0, time.monotonic() + 15
        while clicks < VISITS and time.monotonic() < deadline:
            time.sleep(0.2)
            stats = client.get(f"/api/{code}/stats", headers=owner)
            stats.raise_for_status()
            clicks = stats.json()["click_count"]
        if clicks != VISITS:
            raise SystemExit(f"Expected {VISITS} clicks, but {clicks} were counted")
    print(f"OK: {VISITS} visits redirected and counted")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8080")
