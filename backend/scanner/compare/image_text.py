"""Gap 1 extension: what OCR reads in each stored image, compared with the page readings.

Each image was read at its stored resolution, with its words mapped onto the page.
- Hard to see: the image's words are checked like page words. Tiny uses the word's line
  height on the page; faint uses the contrast at the mapped box on the 200 DPI page
  render, which is what a person sees.
- Missing from the page: words read in the stored image that neither page reading saw
  in the image's area are an ``ocr_disagreement``, and the safe text gets
  "[uncertain: (nothing) | words]". They are never dropped silently, because the stored
  image is what a downstream tool reads.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image

from scanner.compare.align import RawDiff
from scanner.compare.readings import Uncertain, compare_readings
from scanner.compare.visibility import ocr_hard_to_see
from scanner.config import ScannerSettings
from scanner.models import BBox, PageImage, PageOcr

NOTE = "image"  # RawDiff note: the words come from a stored image


@dataclass(frozen=True)
class ImageText:
    hard: list[RawDiff]
    uncertain: list[Uncertain]


def _center_in(box: BBox, area: BBox) -> bool:
    cx, cy = (box.x0 + box.x1) / 2, (box.y0 + box.y1) / 2
    return area.x0 <= cx <= area.x1 and area.y0 <= cy <= area.y1


def _within(ocr: PageOcr, area: BBox) -> PageOcr:
    return PageOcr(
        page=ocr.page, words=[w for w in ocr.words if _center_in(w.bbox, area)], engine=ocr.engine
    )


def _only_in_image(
    reading: PageOcr, image_ocr: PageOcr, settings: ScannerSettings
) -> list[RawDiff]:
    """Blocks of image words with nothing in ``reading`` at that place."""
    return [
        u.diff
        for u in compare_readings(
            reading,
            image_ocr,
            settings.ocr_noise_min_similarity,
            settings.line_match_min_score,
            settings.ocr_noise_max_conf,
        )
        if not u.diff.page_tokens and u.diff.file_tokens
    ]


def _before(first: PageOcr, box: BBox | None) -> int:
    """Index of the first-reading word (reading order) the marker goes before."""
    words = sorted(first.words, key=lambda w: w.line)
    if box is None:
        return len(words)
    cy = (box.y0 + box.y1) / 2
    for i, w in enumerate(words):
        if (w.bbox.y0 + w.bbox.y1) / 2 > cy:
            return i
    return len(words)


def image_text(
    first: PageOcr,
    second: PageOcr,
    image: PageImage,
    image_ocr: PageOcr,
    page_render: Image.Image,
    dpi: int,
    settings: ScannerSettings,
) -> ImageText:
    hard = [h.diff for h in ocr_hard_to_see(image_ocr, page_render, dpi, settings)]
    if not image_ocr.words:
        return ImageText(hard, [])
    missing_second = {
        t.key
        for d in _only_in_image(_within(second, image.box), image_ocr, settings)
        for t in d.file_tokens
    }
    uncertain: list[Uncertain] = []
    for d in _only_in_image(_within(first, image.box), image_ocr, settings):
        # Seen by the second page reading: that is already a disagreement between the two
        # page readings, so it is not repeated. Kept when any word is missing from both.
        if not any(t.key in missing_second for t in d.file_tokens):
            continue
        diff = RawDiff(d.type, d.page, None, (), d.file_tokens, d.kinds, note=NOTE)
        uncertain.append(Uncertain(diff, (), _before(first, diff.box)))
    return ImageText(hard, uncertain)
