"""Verdict rules (explained in docs/verdicts.md).

BLOCKED is decided before this point (any rejection, OCR failure or internal error).
For a file that was read and OCR'd completely, PASSED needs every one of these to hold;
anything else is NEEDS_REVIEW. One bad page makes the whole file NEEDS_REVIEW.
"""

from __future__ import annotations

from scanner.models import (
    CrossCheck,
    DifferenceType,
    Finding,
    PageSummary,
    Verdict,
    VerdictReason,
)

# Differences between the page and the file (the extractor comparison).
COMPARISON_TYPES = frozenset(
    {
        DifferenceType.EXTRA_TEXT,
        DifferenceType.MISSING_TEXT,
        DifferenceType.CHANGED_TEXT,
        DifferenceType.CHANGED_ORDER,
    }
)

# Pages whose visible text could not be compared with the file (gap 2).
NOT_CHECKED = frozenset({CrossCheck.PARTLY, CrossCheck.OCR_ONLY, CrossCheck.UNSURE_BLANK})


class IncompleteScan(Exception):
    """Pages are missing from the summaries. Never decided as a pass."""


def decide(
    page_count: int, pages: list[PageSummary], findings: list[Finding]
) -> tuple[Verdict, list[VerdictReason]]:
    if page_count < 1 or sorted(p.page for p in pages) != list(range(1, page_count + 1)):
        raise IncompleteScan
    reasons: list[VerdictReason] = []
    kinds = {f.type for f in findings}
    if kinds & COMPARISON_TYPES:
        reasons.append(VerdictReason.DIFFERENCES)
    if DifferenceType.HARD_TO_SEE_TEXT in kinds:
        reasons.append(VerdictReason.HARD_TO_SEE_TEXT)
    if DifferenceType.OCR_DISAGREEMENT in kinds:
        reasons.append(VerdictReason.OCR_DISAGREEMENT)
    if any(p.low_confidence for p in pages):
        reasons.append(VerdictReason.LOW_OCR_CONFIDENCE)
    if any(p.check_errors for p in pages):
        reasons.append(VerdictReason.CHECK_ERROR)
    if any(p.extractor_errors for p in pages):
        reasons.append(VerdictReason.EXTRACTOR_ERROR)
    if any(p.compare_limit for p in pages):
        reasons.append(VerdictReason.COMPARE_LIMIT)
    if any(p.cross_check in NOT_CHECKED for p in pages):
        reasons.append(VerdictReason.NOT_CROSS_CHECKED)
    if DifferenceType.ACTUAL_TEXT_MISMATCH in kinds:
        reasons.append(VerdictReason.ACTUAL_TEXT_MISMATCH)
    if any(p.actualtext_unchecked for p in pages):
        reasons.append(VerdictReason.ACTUALTEXT_UNCHECKED)
    return (Verdict.NEEDS_REVIEW if reasons else Verdict.PASSED), reasons
