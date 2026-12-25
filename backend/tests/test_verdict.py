"""Verdict rules: PASSED only when every condition holds; one bad page decides the file."""

import pytest

from scanner.models import (
    CheckError,
    DifferenceType,
    Extractor,
    Finding,
    PageSummary,
    Severity,
    Verdict,
    VerdictReason,
)
from scanner.verdict import IncompleteScan, decide


def _pages(n: int, **bad: object) -> list[PageSummary]:
    pages = [
        PageSummary(page=p, differences=0, ocr_mean_conf=95.0, low_confidence=False)
        for p in range(1, n + 1)
    ]
    if bad:
        pages[-1] = pages[-1].model_copy(update=bad)
    return pages


FINDING = Finding(
    id="d-1",
    type=DifferenceType.EXTRA_TEXT,
    severity=Severity.MEDIUM,
    pages=[2],
    boxes=[],
    page_text="",
    file_text="x",
    extractors=[Extractor.PYPDF],
    title="t",
    explanation="e.",
)


def test_clean_file_passes() -> None:
    assert decide(3, _pages(3), []) == (Verdict.PASSED, [])


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        ({"low_confidence": True}, VerdictReason.LOW_OCR_CONFIDENCE),
        (
            {"check_errors": [CheckError(page=3, check="fonts", error="X")]},
            VerdictReason.CHECK_ERROR,
        ),
        ({"extractor_errors": [Extractor.PYPDF]}, VerdictReason.EXTRACTOR_ERROR),
        ({"compare_limit": True}, VerdictReason.COMPARE_LIMIT),
    ],
)
def test_one_bad_page_needs_review(bad: dict[str, object], reason: VerdictReason) -> None:
    assert decide(3, _pages(3, **bad), []) == (Verdict.NEEDS_REVIEW, [reason])


def test_any_difference_needs_review() -> None:
    assert decide(3, _pages(3), [FINDING]) == (Verdict.NEEDS_REVIEW, [VerdictReason.DIFFERENCES])


def test_reasons_accumulate() -> None:
    verdict, reasons = decide(3, _pages(3, low_confidence=True), [FINDING])
    assert verdict == Verdict.NEEDS_REVIEW
    assert reasons == [VerdictReason.DIFFERENCES, VerdictReason.LOW_OCR_CONFIDENCE]


@pytest.mark.parametrize("count", [0, 2, 4])
def test_incomplete_scan_is_never_decided(count: int) -> None:
    with pytest.raises(IncompleteScan):
        decide(count, _pages(3), [])
