"""Titles and explanations come from fixed templates."""

from scanner.compare.align import RawDiff, compare_tokens
from scanner.compare.normalize import tokens_from_lines
from scanner.compare.severity import Kind
from scanner.compare.titles import HIGH_NOTE, MAX_QUOTE, explanation, quote, title
from scanner.models import DifferenceType, Extractor


def _diff(page: str, file: str) -> RawDiff:
    def toks(s: str):
        return [
            t for line in tokens_from_lines([[(w, None, None) for w in s.split()]]) for t in line
        ]

    (d,) = compare_tokens(1, Extractor.PDFIUM, toks(page), toks(file) if file else [], 0.8)
    return d


def test_number_change() -> None:
    d = _diff("Total: 100.00 USD", "Total: 900.00 USD")
    assert title(d) == "A number changes from 100.00 to 900.00"
    assert explanation(d).endswith(HIGH_NOTE)


def test_date_change() -> None:
    assert title(_diff("Due 15 January 2026", "Due 15 July 2026")) == (
        'A date changes from "January" to "July"'
    )


def test_word_change() -> None:
    assert title(_diff("Status: APPROVED", "Status: DECLINED")) == (
        'The page says "APPROVED" but the file says "DECLINED"'
    )


def test_extra_and_missing() -> None:
    extra = _diff("REJECT", "REJECT now ACCEPT")
    assert title(extra) == 'The file has text that is not on the page: "now ACCEPT"'
    missing = _diff("is not due", "is due")
    assert title(missing) == 'Words on the page are missing from the file: "not"'
    whole = _diff("scanned words", "")
    assert title(whole) == "The file has no text for this page, only the page image has words"


def test_order() -> None:
    assert title(_diff("UNTIED", "UN IT ED")) == (
        'The letters are in a different order: the page shows "UNTIED", the file says "UN IT ED"'
    )


def test_every_type_has_an_explanation() -> None:
    for kind in DifferenceType:
        d = RawDiff(kind, 1, Extractor.PYPDF, (), (), frozenset())
        assert explanation(d) and "." in explanation(d)
    high = RawDiff(DifferenceType.EXTRA_TEXT, 1, Extractor.PYPDF, (), (), frozenset({Kind.DATE}))
    assert explanation(high).endswith(HIGH_NOTE)


def test_long_quotes_are_cut() -> None:
    q = quote("word " * 50)
    assert len(q) == MAX_QUOTE + 2 and q.endswith('…"')
