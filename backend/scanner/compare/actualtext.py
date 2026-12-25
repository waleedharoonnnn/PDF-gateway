"""Gap 3: compare every ActualText value with the words OCR reads at the same place.

Comparing extractors with OCR misses ActualText that the extractors ignore (pdfium and
pypdf both skip structure-tree ActualText), but other programs honor it. So each value
is compared with the OCR words whose centers fall in its box, in either reading.

Not flagged (normal uses): a value that matches after normalizing (NFKC splits
ligatures, case, punctuation at word ends), a value that joins a hyphenated word or
drops spaces, small OCR noise in ordinary words, and an empty value over punctuation.

Flagged: anything else is an ``actual_text_mismatch``; numbers, dates, negations and
approve/reject words make it high severity. A value that cannot be decoded or placed on
the page is counted as unchecked, which needs review.
"""

from __future__ import annotations

from dataclasses import dataclass

from rapidfuzz import fuzz

from scanner.compare.align import RawDiff
from scanner.compare.normalize import Token, key_of, normalize_text
from scanner.compare.severity import protected_change
from scanner.config import ScannerSettings
from scanner.models import ActualTextSpan, BBox, DifferenceType, OcrWord, PageOcr

MARGIN = 0.25  # the box is widened by this share of its height (OCR boxes are looser)


@dataclass(frozen=True)
class ActualTextResult:
    diffs: list[RawDiff]
    unchecked: int


def _words_in(ocr: PageOcr, box: BBox) -> list[OcrWord]:
    m = max(1.0, (box.y1 - box.y0) * MARGIN)
    out = [
        w
        for w in ocr.words
        if box.x0 - m <= (w.bbox.x0 + w.bbox.x1) / 2 <= box.x1 + m
        and box.y0 - m <= (w.bbox.y0 + w.bbox.y1) / 2 <= box.y1 + m
    ]
    return sorted(out, key=lambda w: (w.line, w.bbox.x0))


def _tokens(words: list[OcrWord]) -> list[Token]:
    out = []
    for w in words:
        for part in normalize_text(w.text).split():
            if key_of(part):
                out.append(Token(text=part, key=key_of(part), line=w.line, box=w.bbox, conf=w.conf))
    return out


def _same(page: list[str], value: list[str], noise: float) -> bool:
    a = "".join(page).replace("-", "")
    b = "".join(value).replace("-", "")
    if a == b:
        return True
    if protected_change(page, value):
        return False
    return bool(a and b) and fuzz.ratio(a, b) / 100 >= noise


def compare_actual_texts(
    spans: list[ActualTextSpan], first: PageOcr, second: PageOcr, settings: ScannerSettings
) -> ActualTextResult:
    diffs: list[RawDiff] = []
    unchecked = 0
    for span in spans:
        if span.text is None or span.box is None:
            unchecked += 1
            continue
        value = [
            Token(text=p, key=key_of(p), line=0, box=span.box)
            for p in normalize_text(span.text).split()
            if key_of(p)
        ]
        readings = [_tokens(_words_in(r, span.box)) for r in (first, second)]
        if any(
            _same([t.key for t in seen], [t.key for t in value], settings.ocr_noise_min_similarity)
            for seen in readings
        ):
            continue
        shown = readings[0] or readings[1]
        kinds = frozenset(protected_change([t.key for t in shown], [t.key for t in value]))
        diffs.append(
            RawDiff(
                DifferenceType.ACTUAL_TEXT_MISMATCH,
                span.page,
                None,
                tuple(shown),
                tuple(value),
                kinds,
                note=span.source,
            )
        )
    return ActualTextResult(diffs, unchecked)
