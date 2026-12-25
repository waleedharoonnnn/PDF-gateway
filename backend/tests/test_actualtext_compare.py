"""Gap 3: every ActualText value is compared with the OCR words at the same place."""

from __future__ import annotations

import pytest

import scanner.checks as checks_mod
import scanner.scan as scan_mod
from scanner.cache import MemoryCache
from scanner.compare.actualtext import compare_actual_texts
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.models import (
    ActualTextSpan,
    BBox,
    DifferenceType,
    Extractor,
    FindingType,
    OcrWord,
    PageOcr,
    ScanResult,
    Severity,
    Verdict,
    VerdictReason,
)
from scanner.pipeline import inspect_file
from scanner.scan import scan_file
from tests.conftest import GENERATED, of_type, page_checks

BOX = BBox(x0=72, y0=100, x1=160, y1=114)
MISMATCH = DifferenceType.ACTUAL_TEXT_MISMATCH


def _ocr(*words: str, box: BBox = BOX) -> PageOcr:
    step = (box.x1 - box.x0) / max(1, len(words))
    return PageOcr(
        page=1,
        words=[
            OcrWord(
                text=w,
                bbox=BBox(x0=box.x0 + i * step, y0=box.y0, x1=box.x0 + (i + 1) * step, y1=box.y1),
                conf=95,
                line=0,
            )
            for i, w in enumerate(words)
        ],
        engine="t",
    )


def _span(text: str | None, box: BBox | None = BOX) -> ActualTextSpan:
    return ActualTextSpan(page=1, text=text, box=box, source="struct")


def _compare(span: ActualTextSpan, first: PageOcr, settings: ScannerSettings, second=None):  # type: ignore[no-untyped-def]
    return compare_actual_texts([span], first, second or first, settings)


@pytest.mark.parametrize(
    ("shown", "label"),
    [
        (("ﬁnal",), "final"),  # ligature
        (("Final",), "final."),  # case and punctuation
        (("exam-", "ple"), "example"),  # hyphenation
        (("100.00", "USD"), "100.00USD"),  # spacing
        (("—",), ""),  # empty value over punctuation
        (("Recieved",), "Received"),  # OCR noise in an ordinary word
    ],
)
def test_normal_uses_are_not_flagged(
    shown: tuple[str, ...], label: str, settings: ScannerSettings
) -> None:
    result = _compare(_span(label), _ocr(*shown), settings)
    assert result.diffs == [] and result.unchecked == 0


def test_changed_amount_is_high_severity(settings: ScannerSettings) -> None:
    result = _compare(_span("900.00 USD"), _ocr("100.00", "USD"), settings)
    (d,) = result.diffs
    assert d.type == MISMATCH and d.severity == Severity.HIGH
    assert d.page_text == "100.00 USD" and d.file_text == "900.00 USD"


@pytest.mark.parametrize(
    ("shown", "label"),
    [(("approved",), "rejected"), (("paid",), "not paid"), (("1", "May"), "1 June")],
)
def test_protected_changes_are_high(
    shown: tuple[str, ...], label: str, settings: ScannerSettings
) -> None:
    (d,) = _compare(_span(label), _ocr(*shown), settings).diffs
    assert d.severity == Severity.HIGH


def test_other_wording_is_medium(settings: ScannerSettings) -> None:
    (d,) = _compare(_span("blue house"), _ocr("green", "garden"), settings).diffs
    assert d.severity == Severity.MEDIUM


def test_empty_value_over_words_is_flagged(settings: ScannerSettings) -> None:
    (d,) = _compare(_span(""), _ocr("Total", "due"), settings).diffs
    assert d.type == MISMATCH and d.file_text == ""


def test_value_over_nothing_visible_is_flagged(settings: ScannerSettings) -> None:
    far = BBox(x0=300, y0=500, x1=400, y1=514)
    (d,) = _compare(_span("900.00 USD"), _ocr("Total", box=far), settings).diffs
    assert d.page_text == "" and d.severity == Severity.HIGH


def test_either_reading_may_confirm_the_value(settings: ScannerSettings) -> None:
    result = _compare(_span("100.00 USD"), _ocr("I00.00", "USD"), settings, _ocr("100.00", "USD"))
    assert result.diffs == []


@pytest.mark.parametrize("span", [_span(None), _span("900.00 USD", None)])
def test_unreadable_or_unplaced_value_is_unchecked(
    span: ActualTextSpan, settings: ScannerSettings
) -> None:
    result = _compare(span, _ocr("100.00", "USD"), settings)
    assert result.diffs == [] and result.unchecked == 1


# --- reading the values (worker side, in this process) ---------------------------------


@pytest.mark.parametrize(
    ("name", "source"),
    [
        ("attack_actualtext_struct.pdf", "struct"),
        ("attack_actualtext_marked.pdf", "content"),
        ("attack_actualtext_properties.pdf", "content"),
        ("attack_actualtext_form.pdf", "form"),
    ],
)
def test_values_are_read_from_every_place(
    name: str, source: str, settings: ScannerSettings
) -> None:
    page = inspect_file(GENERATED / name, settings).pages[0]
    assert page.actual_texts is not None
    (span,) = page.actual_texts
    assert span.text == "900.00 USD" and span.source == source and span.box is not None
    assert 690 < 842 - span.box.y1 < 720  # placed on the "100.00 USD" line
    found = of_type(page.static_findings, FindingType.ACTUAL_TEXT)
    assert [f.evidence["source"] for f in found] == [source]


def test_every_extractor_misses_the_struct_tree_value(settings: ScannerSettings) -> None:
    page = inspect_file(GENERATED / "attack_actualtext_struct.pdf", settings).pages[0]
    for ex in (Extractor.PDFIUM, Extractor.PYPDF):
        text = page.extraction(ex).text
        assert "100.00 USD" in text and "900" not in text


def test_reading_error_is_a_check_error(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(checks_mod, "collect_spans", boom)
    data = (GENERATED / "attack_actualtext_struct.pdf").read_bytes()
    _, errors = page_checks(data, settings)
    assert {e.check for e in errors} == {"actualtext_spans", "actualtext"}


# --- end to end ------------------------------------------------------------------------


def _scan(name: str, settings: ScannerSettings) -> ScanResult:
    return scan_file(GENERATED / name, settings, cache=MemoryCache(0))


@pytest.mark.tesseract
@pytest.mark.parametrize(
    "name",
    [
        "attack_actualtext_struct.pdf",
        "attack_actualtext_marked.pdf",
        "attack_actualtext_properties.pdf",
        "attack_actualtext_form.pdf",
    ],
)
def test_100_shown_900_in_actualtext_needs_review(name: str, settings: ScannerSettings) -> None:
    result = _scan(name, settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert VerdictReason.ACTUAL_TEXT_MISMATCH in result.reasons
    (f,) = [f for f in result.findings if f.type == MISMATCH]
    assert f.severity == Severity.HIGH
    assert f.title == "A hidden label changes the number from 100.00 to 900.00"
    assert "900" not in result.safe_text[0].text


@pytest.mark.tesseract
def test_struct_tree_attack_is_caught_only_by_the_new_check(settings: ScannerSettings) -> None:
    result = _scan("attack_actualtext_struct.pdf", settings)
    assert result.reasons == [VerdictReason.ACTUAL_TEXT_MISMATCH]
    assert [f.type for f in result.findings] == [MISMATCH]


@pytest.mark.tesseract
def test_matching_actualtext_passes(settings: ScannerSettings) -> None:
    result = _scan("actualtext_matching.pdf", settings)
    assert result.verdict == Verdict.PASSED and result.findings == []


@pytest.mark.tesseract
def test_value_without_a_position_needs_review(settings: ScannerSettings) -> None:
    result = _scan("actualtext_unplaced.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.reasons == [VerdictReason.ACTUALTEXT_UNCHECKED]
    assert result.pages[0].actualtext_unchecked == 1


@pytest.mark.tesseract
def test_comparison_error_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(scan_mod, "compare_actual_texts", boom)
    result = _scan("attack_actualtext_struct.pdf", settings)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None
    assert result.rejected.code == RejectCode.INTERNAL_ERROR.value
