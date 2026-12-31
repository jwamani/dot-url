"""The dependency rules of docs/architecture.md, checked against the real imports."""

import ast
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).parents[2] / "src"


def _imports(layer: str) -> Iterator[tuple[Path, str]]:
    for path in (SRC / layer).rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                yield from ((path, alias.name) for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{path} uses a relative import, which this cannot check"
                yield path, node.module or ""


@pytest.mark.parametrize(
    ("layer", "allowed"),
    [
        ("domain", ("src.domain",)),
        # Pydantic describes the input and output of the use cases.
        ("application", ("src.domain", "src.application", "pydantic")),
    ],
)
def test_inner_layers_know_nothing_outside_themselves(layer: str, allowed: tuple[str, ...]) -> None:
    wrong = [
        f"{path.relative_to(SRC)} imports {module}"
        for path, module in _imports(layer)
        if module.split(".")[0] not in sys.stdlib_module_names
        and not any(module == name or module.startswith(f"{name}.") for name in allowed)
    ]

    assert wrong == []


@pytest.mark.parametrize(
    ("layer", "forbidden"),
    [
        # Routes get what they need from the container.
        ("presentation", "src.infrastructure"),
        ("infrastructure", "src.presentation"),
    ],
)
def test_outer_layers_do_not_know_each_other(layer: str, forbidden: str) -> None:
    wrong = [
        f"{path.relative_to(SRC)} imports {module}"
        for path, module in _imports(layer)
        if module.startswith(forbidden)
    ]

    assert wrong == []
