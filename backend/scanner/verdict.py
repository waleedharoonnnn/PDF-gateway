"""Verdict rules (explained in docs/verdicts.md).

BLOCKED is decided before this point (any rejection, OCR failure or internal error).
For a file that was read and OCR'd completely, PASSED needs every one of these to hold;
anything else is NEEDS_REVIEW. One bad page makes the whole file NEEDS_REVIEW.
"""

from __future__ import annotations

from scanner.models import Finding, PageSummary, Verdict, VerdictReason


class IncompleteScan(Exception):
    """Pages are missing from the summaries. Never decided as a pass."""


def decide(
    page_count: int, pages: list[PageSummary], findings: list[Finding]
) -> tuple[Verdict, list[VerdictReason]]:
    if page_count < 1 or sorted(p.page for p in pages) != list(range(1, page_count + 1)):
        raise IncompleteScan
    reasons: list[VerdictReason] = []
    if findings:
        reasons.append(VerdictReason.DIFFERENCES)
    if any(p.low_confidence for p in pages):
        reasons.append(VerdictReason.LOW_OCR_CONFIDENCE)
    if any(p.check_errors for p in pages):
        reasons.append(VerdictReason.CHECK_ERROR)
    if any(p.extractor_errors for p in pages):
        reasons.append(VerdictReason.EXTRACTOR_ERROR)
    if any(p.compare_limit for p in pages):
        reasons.append(VerdictReason.COMPARE_LIMIT)
    return (Verdict.NEEDS_REVIEW if reasons else Verdict.PASSED), reasons
