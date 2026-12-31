"""Tests for the log format."""

import json
import logging
import sys

from src.config.logging_conf import JsonFormatter, request_id


def _format(message: str, **values: object) -> dict[str, object]:
    record = logging.makeLogRecord({"msg": message, "name": "test", "levelname": "INFO", **values})
    line = JsonFormatter().format(record)
    assert "\n" not in line
    parsed: dict[str, object] = json.loads(line)
    return parsed


def test_line_has_the_request_id_and_extra_fields() -> None:
    token = request_id.set("abc")
    try:
        line = _format("Slow request", seconds=1.5)
    finally:
        request_id.reset(token)

    assert line["message"] == "Slow request"
    assert line["request_id"] == "abc"
    assert line["seconds"] == 1.5
    assert "request_id" not in _format("Outside of a request")


def test_error_with_several_lines_stays_one_log_line() -> None:
    try:
        raise ValueError("first\nsecond")
    except ValueError:
        line = _format("It broke", exc_info=sys.exc_info())

    assert "first\nsecond" in str(line["error"])
