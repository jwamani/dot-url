from base64 import urlsafe_b64encode
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from src.application.pagination import LinkCursor
from src.domain.exceptions.link_exceptions import InvalidCursorError


def test_cursor_survives_the_round_trip_exactly() -> None:
    cursor = LinkCursor(datetime(2027, 1, 2, 3, 4, 5, 678901, tzinfo=UTC), uuid4())

    assert LinkCursor.decode(cursor.encode()) == cursor


@pytest.mark.parametrize(
    "value",
    [
        "",
        "x",
        "not base64 é",
        urlsafe_b64encode(b"2027-01-01").decode(),
        urlsafe_b64encode(b"yesterday 123").decode(),
        urlsafe_b64encode(b"\xff\xfe").decode(),
        # Without a time zone, Postgres could not compare it.
        urlsafe_b64encode(f"2027-01-01T00:00:00 {uuid4()}".encode()).decode(),
    ],
)
def test_anything_else_is_rejected(value: str) -> None:
    with pytest.raises(InvalidCursorError):
        LinkCursor.decode(value)
