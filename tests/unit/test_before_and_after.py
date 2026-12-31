"""The code that docs/before-and-after.md shows as today's must be in the project."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
_TODAY = re.compile(r"^\*\*Today\*\*, `([^`]+)`.*?^```python\n(.*?)^```", re.MULTILINE | re.DOTALL)
SNIPPETS = _TODAY.findall((ROOT / "docs/before-and-after.md").read_text())


def _lines(code: str) -> list[str]:
    # The document adds comments of its own, marked with an arrow, and leaves out those for ruff.
    lines = (re.sub(r"\s*# (◀|noqa).*", "", line).rstrip() for line in code.splitlines())
    return [line for line in lines if line.strip() not in {"", "..."}]


def test_snippets_are_found() -> None:
    assert len(SNIPPETS) > 10


@pytest.mark.parametrize(("path", "snippet"), SNIPPETS)
def test_shown_code_is_still_real(path: str, snippet: str) -> None:
    real = _lines((ROOT / path).read_text())

    assert [line for line in _lines(snippet) if line not in real] == []
