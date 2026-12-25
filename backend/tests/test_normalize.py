"""Normalization: NFKC, ligatures, invisible characters, quotes, hyphenation, keys."""

import pytest

from scanner.compare.normalize import key_of, normalize_text, tokens_from_lines
from scanner.models import BBox


def _keys(*lines: str) -> list[list[str]]:
    toks = tokens_from_lines([[(w, None, None) for w in line.split(" ")] for line in lines])
    return [[t.key for t in line] for line in toks]


def test_ligatures_and_compatibility_forms() -> None:
    assert normalize_text("\ufb01nal \ufb02ow") == "final flow"
    assert normalize_text("\uff21\uff22") == "AB"  # full-width letters


def test_invisible_characters_removed() -> None:
    assert normalize_text("pa\u00adid") == "paid"
    assert normalize_text("ap\u200bpro\u200dved\ufeff") == "approved"


def test_quotes_and_dashes_unified() -> None:
    assert normalize_text("\u201cdon\u2019t\u201d \u2013 \u2014") == '"don\'t" - -'


@pytest.mark.parametrize(
    ("word", "key"),
    [
        ("Approved.", "approved"),
        ("(900.00)", "900.00"),
        ("\u201cHello\u201d", "hello"),
        ("...", ""),
        ("don\u2019t", "don't"),
        ("1,250.00", "1,250.00"),
        ("$100", "$100"),
    ],
)
def test_keys(word: str, key: str) -> None:
    assert key_of(word) == key


def test_whitespace_collapsed_and_punctuation_only_dropped() -> None:
    assert _keys("Total  due :   100") == [["total", "due", "100"]]


def test_hyphen_at_line_end_joined() -> None:
    assert _keys("the exam-", "ple ends") == [["the", "example"], ["ends"]]


def test_hyphen_before_capital_kept() -> None:
    # "Jean-" + "Paul" style breaks are ambiguous; only lowercase continuations are joined.
    assert _keys("see page-", "Two") == [["see", "page"], ["two"]]  # not joined into "pagetwo"


def test_joined_word_keeps_both_boxes() -> None:
    a, b = BBox(x0=10, y0=10, x1=50, y1=20), BBox(x0=10, y0=30, x1=30, y1=40)
    toks = tokens_from_lines([[("exam-", a, 90.0)], [("ple", b, 80.0)]])
    word = toks[0][0]
    assert word.text == "example" and word.conf == 80.0
    assert word.box == BBox(x0=10, y0=10, x1=50, y1=40)
