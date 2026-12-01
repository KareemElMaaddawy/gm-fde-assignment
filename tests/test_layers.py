"""AGENTS.md, layout: imports point inward, and `domain` is pure."""

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

import receptionist

ROOT = Path(receptionist.__file__).parent
PROJECT = "receptionist"

# A list of what is allowed, so a new way of doing I/O is caught without naming it here.
ALLOWED_IN_DOMAIN = {
    "collections",
    "dataclasses",
    "datetime",
    "enum",
    "heapq",
    "itertools",
    "rapidfuzz",
    "re",
    "typing",
    "unicodedata",
}
IO_CALLS = {"open", "print", "input", "exec", "eval", "__import__", "breakpoint"}
CLOCK_CALLS = {"now", "today", "utcnow", "fromtimestamp"}
ALLOWED_LAYERS = {
    "domain": {"domain"},
    "data": {"data", "domain", "settings"},
    "agent": {"agent", "data", "domain", "settings"},
}


def imported(tree: ast.AST) -> Iterator[str]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            yield from (alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            yield "." * node.level + (node.module or "")
            if node.module == PROJECT:
                yield from (f"{PROJECT}.{alias.name}" for alias in node.names)


def impurities(source: str) -> list[str]:
    tree = ast.parse(source)
    found = []
    for name in imported(tree):
        ours = name.startswith(f"{PROJECT}.domain")
        if not ours and name.split(".")[0] not in ALLOWED_IN_DOMAIN:
            found.append(f"import {name}")
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if isinstance(node.func, ast.Name) and node.func.id in IO_CALLS:
            found.append(f"call {node.func.id}")
        if isinstance(node.func, ast.Attribute) and node.func.attr in CLOCK_CALLS:
            found.append(f"call {node.func.attr}")
    return found


def outward(layer: str, source: str) -> list[str]:
    ours = [name.split(".") for name in imported(ast.parse(source)) if name.startswith(PROJECT)]
    return [".".join(p) for p in ours if len(p) > 1 and p[1] not in ALLOWED_LAYERS[layer]]


def modules(layer: str) -> list[Path]:
    return sorted((ROOT / layer).rglob("*.py"))


@pytest.mark.parametrize("path", modules("domain"), ids=lambda path: path.name)
def test_domain_is_pure(path: Path) -> None:
    assert impurities(path.read_text()) == []


@pytest.mark.parametrize("layer", ALLOWED_LAYERS)
def test_imports_point_inward(layer: str) -> None:
    assert [hit for path in modules(layer) for hit in outward(layer, path.read_text())] == []


@pytest.mark.parametrize(
    "source",
    [
        "from receptionist.data import schema",
        "from receptionist import settings",
        "from . import names",
        "import sqlite3",
        "from pathlib import Path",
        "import time",
        "from datetime import datetime\nnow = datetime.now()",
        "from datetime import date\ndef f(d=date.today()): ...",
        "def f(path): return open(path)",
        "def f():\n    import os",
    ],
)
def test_the_check_sees_a_broken_rule(source: str) -> None:
    assert impurities(source)


def test_the_check_sees_an_outward_import() -> None:
    assert outward("data", "from receptionist.agent import guard")
    assert outward("agent", "import receptionist.voice.session")


def imports_evals(source: str) -> bool:
    return any(name.split(".")[0] == "evals" for name in imported(ast.parse(source)))


def test_src_does_not_import_evals() -> None:
    """The labels must not be able to reach the agent."""
    assert [p for p in ROOT.rglob("*.py") if imports_evals(p.read_text())] == []


@pytest.mark.parametrize("source", ["import evals.cases", "from evals import cases"])
def test_the_check_sees_an_import_of_evals(source: str) -> None:
    assert imports_evals(source)
