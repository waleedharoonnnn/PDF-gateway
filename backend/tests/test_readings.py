"""Two OCR readings of a page: disagreements and the safe text markers."""

from scanner.compare.readings import NOTHING, build_safe_text, compare_readings
from scanner.models import BBox, DifferenceType, OcrWord, PageOcr

NOISE, LINE_MIN = 0.8, 50


def _ocr(*lines: str) -> PageOcr:
    words = []
    for n, line in enumerate(lines, start=1):
        for i, text in enumerate(line.split()):
            box = BBox(x0=10 + 40 * i, y0=20 * n, x1=45 + 40 * i, y1=20 * n + 12)
            words.append(OcrWord(text=text, bbox=box, conf=95, line=n))
    return PageOcr(page=1, engine="test", words=words)


def _diffs(a: PageOcr, b: PageOcr) -> list[tuple[str, str]]:
    return [(u.diff.page_text, u.diff.file_text) for u in compare_readings(a, b, NOISE, LINE_MIN)]


def test_same_readings_agree() -> None:
    a = _ocr("Refund total 450 EUR", "Signed by the buyer")
    assert compare_readings(a, _ocr("Refund total 450 EUR", "Signed by the buyer"), 0.8, 50) == []


def test_spacing_only_is_ignored() -> None:
    assert _diffs(_ocr("Refund total 450 EUR"), _ocr("Re fund total 450 EUR")) == []


def test_small_noise_in_an_ordinary_word_is_ignored() -> None:
    assert (
        _diffs(_ocr("The documentation is attached"), _ocr("The docurnentation is attached")) == []
    )


def test_a_different_number_is_a_disagreement() -> None:
    found = compare_readings(_ocr("Refund total 450 EUR"), _ocr("Refund total 950 EUR"), NOISE, 50)
    assert [(u.diff.page_text, u.diff.file_text) for u in found] == [("450", "950")]
    assert found[0].diff.type == DifferenceType.OCR_DISAGREEMENT
    assert "number" in {k.value for k in found[0].diff.kinds}


def test_negation_and_decision_words_are_disagreements() -> None:
    assert _diffs(_ocr("The claim is approved"), _ocr("The claim is not approved")) == [("", "not")]
    assert _diffs(_ocr("Status accepted"), _ocr("Status rejected")) == [("accepted", "rejected")]


def test_a_date_change_is_a_disagreement() -> None:
    assert _diffs(_ocr("Due 12 March 2026"), _ocr("Due 12 May 2026")) == [("March", "May")]


def test_words_read_at_only_one_resolution_are_a_disagreement() -> None:
    found = _diffs(_ocr("Refund form"), _ocr("Refund form", "Refund total 450 EUR"))
    assert found == [("", "Refund total 450 EUR")]


def test_safe_text_marks_both_readings() -> None:
    a, b = _ocr("Refund total 450 EUR"), _ocr("Refund total 950 EUR")
    text, n, hard = build_safe_text(a, compare_readings(a, b, NOISE, LINE_MIN), {})
    assert text == "Refund total [uncertain: 450 | 950] EUR" and (n, hard) == (1, 0)


def test_safe_text_shows_words_only_one_reading_saw() -> None:
    a, b = _ocr("Refund form"), _ocr("Refund form", "Refund total 450 EUR")
    text, n, _ = build_safe_text(a, compare_readings(a, b, NOISE, LINE_MIN), {})
    assert text == f"Refund form [uncertain: {NOTHING} | Refund total 450 EUR]" and n == 1
    text, n, _ = build_safe_text(b, compare_readings(b, a, NOISE, LINE_MIN), {})
    assert text == f"Refund form\n[uncertain: Refund total 450 EUR | {NOTHING}]" and n == 1


def test_safe_text_marks_hard_to_see_words() -> None:
    a = _ocr("Deposit terms", "not refundable")
    text, n, hard = build_safe_text(a, [], {2: "not refundable", 3: ""})
    assert text == "Deposit terms\n[hard to see: not refundable]" and (n, hard) == (0, 1)


def test_safe_text_without_markers_is_the_first_reading() -> None:
    a = _ocr("Deposit terms", "held for one month")
    assert build_safe_text(a, [], {}) == ("Deposit terms\nheld for one month", 0, 0)


def _unsure(text: str, conf: float) -> PageOcr:
    box = BBox(x0=10, y0=20, x1=45, y1=32)
    return PageOcr(page=1, engine="test", words=[OcrWord(text=text, bbox=box, conf=conf, line=1)])


def test_short_unsure_readings_are_noise() -> None:
    assert compare_readings(_unsure("pt", 30), _unsure("if", 25), NOISE, LINE_MIN, 60) == []


def test_short_readings_that_matter_are_still_disagreements() -> None:
    assert compare_readings(_unsure("7", 30), _unsure("1", 25), NOISE, LINE_MIN, 60)
    assert compare_readings(_unsure("no", 30), _unsure("so", 25), NOISE, LINE_MIN, 60)
    assert compare_readings(_unsure("pt", 95), _unsure("if", 95), NOISE, LINE_MIN, 60)
