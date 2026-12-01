"""A7: the page has words for everything the rules can decide. It reads `view.ts` as text."""

import re
from enum import StrEnum
from pathlib import Path

import pytest

from receptionist.domain.model import (
    CallerKind,
    ConflictKind,
    Dropped,
    Match,
    Outcome,
    Reason,
    Relation,
)

VIEW = (Path(__file__).parents[2] / "frontend" / "src" / "view.ts").read_text()


def labelled(view: str, name: str) -> set[str]:
    block = re.search(rf"^const {name}: Labels = {{\n(.*?)^}};", view, re.MULTILINE | re.DOTALL)
    assert block, f"no {name} in view.ts"
    return set(re.findall(r'^  (\w+):\s*"[^"]', block[1], re.MULTILINE)) | set(
        re.findall(r'^  (\w+):\n    "[^"]', block[1], re.MULTILINE)
    )


def without_label(view: str, name: str, kind: type[StrEnum], *exempt: StrEnum) -> set[str]:
    return {member.value for member in kind if member not in exempt} - labelled(view, name)


@pytest.mark.parametrize(
    ("name", "kind", "exempt"),
    [
        ("OUTCOMES", Outcome, ()),
        ("REASONS", Reason, ()),
        ("RELATIONS", Relation, ()),
        ("CONFLICT_KINDS", ConflictKind, ()),
        ("DROPPED", Dropped, ()),
        ("CALLERS", CallerKind, ()),
        ("MATCHES", Match, (Match.MATCHED,)),  # shown as the client's id
    ],
)
def test_everything_has_a_label(
    name: str, kind: type[StrEnum], exempt: tuple[StrEnum, ...]
) -> None:
    assert without_label(VIEW, name, kind, *exempt) == set()


@pytest.mark.parametrize("name", ["REASONS", "OUTCOMES"])
def test_no_label_for_what_does_not_exist(name: str) -> None:
    kinds: dict[str, type[StrEnum]] = {"REASONS": Reason, "OUTCOMES": Outcome}
    assert labelled(VIEW, name) == {member.value for member in kinds[name]}


@pytest.mark.parametrize("value", ["silence", "unsure", "danger", "conflict_held"])
def test_the_check_sees_a_missing_label(value: str) -> None:
    view = re.sub(rf"^  {value}:.*\n", "", VIEW, flags=re.MULTILINE)
    assert without_label(view, "REASONS", Reason) == {value}
