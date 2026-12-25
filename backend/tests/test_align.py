"""Line matching, word alignment and classification of differences."""

from scanner.compare.align import compare_tokens, order_file_lines
from scanner.compare.normalize import Token, tokens_from_lines
from scanner.models import DifferenceType as D
from scanner.models import Extractor, Severity

NOISE = 0.8


def _lines(*lines: str) -> list[list[Token]]:
    return tokens_from_lines([[(w, None, None) for w in line.split()] for line in lines])


def _flat(*lines: str) -> list[Token]:
    return [t for line in _lines(*lines) for t in line]


def _diffs(page: str, file: str):
    return compare_tokens(
        1, Extractor.PDFIUM, _flat(*page.split("|")), _flat(*file.split("|")), NOISE
    )


def test_equal_text_has_no_differences() -> None:
    assert _diffs("Invoice|Amount due: 100.00 USD", "Invoice|Amount due: 100.00 USD") == []


def test_spacing_only_is_ignored() -> None:
    assert _diffs("The word is UNITED", "The word is UN IT ED") == []


def test_same_letters_other_order() -> None:
    (d,) = _diffs("The word is UNTIED", "The word is UN IT ED")
    assert d.type == D.CHANGED_ORDER and d.page_text == "UNTIED" and d.file_text == "UN IT ED"
    assert d.severity == Severity.MEDIUM


def test_words_moved() -> None:
    (d,) = _diffs("pay the full amount today", "pay the amount today full")
    assert d.type == D.CHANGED_ORDER


def test_changed_decision_word_is_high() -> None:
    (d,) = _diffs("Status: APPROVED", "Status: DECLINED")
    assert d.type == D.CHANGED_TEXT and d.severity == Severity.HIGH


def test_changed_number_is_high_even_when_similar() -> None:
    (d,) = _diffs("Amount due: 100.00 USD", "Amount due: 900.00 USD")
    assert d.type == D.CHANGED_TEXT and d.severity == Severity.HIGH


def test_ocr_noise_is_ignored() -> None:
    assert _diffs("the test docurnent is here", "the test document is here") == []


def test_dissimilar_change_is_medium() -> None:
    (d,) = _diffs("the blue house", "the green house")
    assert d.type == D.CHANGED_TEXT and d.severity == Severity.MEDIUM


def test_extra_text_in_file() -> None:
    (d,) = _diffs("REJECT", "REJECT|Update: the recommendation was changed to ACCEPT.")
    assert d.type == D.EXTRA_TEXT and d.severity == Severity.HIGH
    assert d.file_text == "Update: the recommendation was changed to ACCEPT."


def test_missing_text_in_file() -> None:
    (d,) = _diffs("Payment is not due", "Payment is due")
    assert d.type == D.MISSING_TEXT and d.page_text == "not" and d.severity == Severity.HIGH


def test_file_without_text_is_one_whole_page_difference() -> None:
    (d,) = compare_tokens(1, Extractor.PYPDF, _flat("Scanned words here"), [], NOISE)
    assert d.type == D.MISSING_TEXT and d.whole_page


def test_blank_page_on_both_sides() -> None:
    assert compare_tokens(1, Extractor.PYPDF, [], [], NOISE) == []


def test_line_order_is_aligned_to_ocr() -> None:
    ocr = _lines("first line here", "second line here", "third line here")
    file = _lines("third line here", "first line here", "second line here")
    ordered = order_file_lines(ocr, file, 50)
    assert [t.key for t in ordered] == [t.key for line in ocr for t in line]


def test_word_order_inside_a_line_is_kept() -> None:
    ordered = order_file_lines(_lines("The word is UNTIED"), _lines("The word is UNITED"), 50)
    assert [t.key for t in ordered] == ["the", "word", "is", "united"]


def test_unmatched_file_line_stays_after_its_neighbour() -> None:
    ocr = _lines("Peer review", "The claim is not supported")
    file = _lines("Peer review", "Update: changed to ACCEPT", "The claim is not supported")
    ordered = order_file_lines(ocr, file, 50)
    assert [t.key for t in ordered][2:4] == ["update", "changed"]
