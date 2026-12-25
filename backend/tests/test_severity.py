"""Protected words: numbers, dates, negations, decisions."""

import pytest

from scanner.compare.severity import Kind, kind_of, protected_change


@pytest.mark.parametrize(
    ("key", "kind"),
    [
        ("900.00", Kind.NUMBER),
        ("15", Kind.NUMBER),
        ("2026-07-15", Kind.NUMBER),
        ("hundred", Kind.NUMBER),
        ("july", Kind.DATE),
        ("not", Kind.NEGATION),
        ("don't", Kind.NEGATION),
        ("approved", Kind.DECISION),
        ("declined", Kind.DECISION),
        ("void", Kind.DECISION),
        ("report", None),
        ("the", None),
    ],
)
def test_kind_of(key: str, kind: Kind | None) -> None:
    assert kind_of(key) == kind


def test_protected_change() -> None:
    assert protected_change(["total", "100"], ["total", "900"]) == {Kind.NUMBER}
    assert protected_change(["was", "approved"], ["was", "not", "approved"]) == {Kind.NEGATION}
    assert protected_change(["approved"], ["declined"]) == {Kind.DECISION}
    assert protected_change(["the", "report"], ["a", "report"]) == set()
    # Same protected words in another order: not a change of protected words.
    assert protected_change(["not", "100"], ["100", "not"]) == set()
    # A repeated number counts.
    assert protected_change(["100"], ["100", "100"]) == {Kind.NUMBER}
