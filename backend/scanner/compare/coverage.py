"""Gap 2: was the page's visible text cross-checked against the file's text?

OCR is compared with the file's text layer. A page with no file text (a scan, or text
drawn only as images) has nothing to compare against, so its OCR words cannot be
confirmed. Such a page is never PASSED: it gets the "not cross-checked" state, shown in
the report as neutral, not as an attack.

Per page:
- The file has text for the page (any extractor without an error has a word):
  - "missing text" whose OCR words all sit inside the page's images is image text with
    no file text to compare: it is taken out of the differences and its box is listed as
    unchecked (PARTLY). Everything else stays a difference (CHECKED).
  - When the image boxes are unknown, nothing is taken out: the differences stay and
    still need review, so this fails closed.
- The file has no text for the page:
  - OCR read words in either reading: OCR_ONLY. The "whole page missing" difference is
    dropped (it would call a normal scan an attack); hard-to-see and OCR disagreement
    differences stay.
  - No words and almost no ink: BLANK, the only state that may pass.
  - No words but ink: UNSURE_BLANK (it may hold text OCR could not read).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image

from scanner.checks.context import ink_fraction
from scanner.compare.align import RawDiff, union
from scanner.compare.normalize import key_of
from scanner.config import ScannerSettings
from scanner.models import BBox, CrossCheck, DifferenceType, PageOcr, PageResult
from scanner.verdict import NOT_CHECKED as NOT_CHECKED_STATES

__all__ = ["NOT_CHECKED_STATES", "Coverage", "page_coverage", "page_has_file_text"]


@dataclass
class Coverage:
    state: CrossCheck
    diffs: list[RawDiff]
    unchecked_boxes: list[BBox] = field(default_factory=list)


def page_has_file_text(page: PageResult) -> bool:
    for ex in page.extractions:
        if ex.error is not None:
            continue
        if any(key_of(w) for w in ex.text.split()):
            return True
    return False


def _inside(box: BBox, images: list[BBox]) -> bool:
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    return any(i.x0 <= cx <= i.x1 and i.y0 <= cy <= i.y1 for i in images)


def _image_only(diff: RawDiff, images: list[BBox]) -> bool:
    if diff.type != DifferenceType.MISSING_TEXT or diff.file_tokens or not diff.page_tokens:
        return False
    boxes = [t.box for t in diff.page_tokens]
    return all(b is not None and _inside(b, images) for b in boxes)


def page_coverage(
    diffs: list[RawDiff],
    page: PageResult,
    ocr: PageOcr,
    second: PageOcr,
    image: Image.Image,
    settings: ScannerSettings,
) -> Coverage:
    """Classify the page and drop the differences that only mean "nothing to compare"."""
    if not page_has_file_text(page):
        if ocr.words or second.words:
            kept = [
                d for d in diffs if not (d.type == DifferenceType.MISSING_TEXT and d.whole_page)
            ]
            return Coverage(CrossCheck.OCR_ONLY, kept)
        rgb = image if image.mode == "RGB" else image.convert("RGB")
        if ink_fraction(rgb, settings.ink_delta) <= settings.blank_max_ink_fraction:
            return Coverage(CrossCheck.BLANK, diffs)
        return Coverage(CrossCheck.UNSURE_BLANK, diffs)

    if page.image_boxes is None or not page.image_boxes:
        return Coverage(CrossCheck.CHECKED, diffs)
    kept = []
    unchecked: list[BBox] = []
    for d in diffs:
        if _image_only(d, page.image_boxes):
            box = union([t.box for t in d.page_tokens])
            if box is not None and box not in unchecked:  # one box per place, not per extractor
                unchecked.append(box)
            continue
        kept.append(d)
    state = CrossCheck.PARTLY if unchecked else CrossCheck.CHECKED
    return Coverage(state, kept, unchecked)
