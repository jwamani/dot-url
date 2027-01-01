"""Send a test message the way a real alert travels, and check that Telegram accepted it.

Run with: make message-test. Works for the stand-in and for the real Telegram.
"""

import re
import time
from datetime import UTC, datetime, timedelta

import httpx

ALERTMANAGER = "http://127.0.0.1:9093"
# Each attempt. The counters for whole notifications only notice a failure after many attempts.
COUNTER = re.compile(
    r'^alertmanager_notification_requests(_failed)?_total\{.*integration="telegram".*\} (\S+)$',
    re.MULTILINE,
)


def accepted_and_refused() -> tuple[float, float]:
    attempts = refused = 0.0
    for is_failure, value in COUNTER.findall(httpx.get(f"{ALERTMANAGER}/metrics").text):
        if is_failure:
            refused += float(value)
        else:
            attempts += float(value)
    return attempts - refused, refused


def wait_until_running() -> None:
    for _ in range(15):
        try:
            httpx.get(f"{ALERTMANAGER}/-/ready").raise_for_status()
            return
        except httpx.HTTPError:
            time.sleep(1)
    raise SystemExit("Alertmanager is not running. Start it with: make metrics-up")


def main() -> None:
    wait_until_running()
    accepted_before, refused_before = accepted_and_refused()
    now = datetime.now(UTC)
    alert = {
        # A new name each time. Otherwise it would count as the same problem, and wait.
        "labels": {"alertname": f"TestMessage{now:%H%M%S}", "severity": "now"},
        "annotations": {
            "summary": "This is a test",
            "action": "Nothing to do. It solves itself within two minutes.",
        },
        "endsAt": (now + timedelta(seconds=30)).isoformat(),
    }
    httpx.post(f"{ALERTMANAGER}/api/v2/alerts", json=[alert]).raise_for_status()
    print("Waiting for the message to be sent...")
    for _ in range(40):
        time.sleep(1)
        accepted, refused = accepted_and_refused()
        if refused > refused_before:
            raise SystemExit("Telegram refused it, or did not answer. Look at: make message-log")
        if accepted > accepted_before:
            print("OK: sent. Look at your phone, or at http://localhost:8081 for the stand-in.")
            return
    raise SystemExit("Nothing was sent within 40 seconds. Look at: make message-log")


if __name__ == "__main__":
    main()
