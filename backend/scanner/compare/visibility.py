"""Text a program can read but a person may miss: very faint or very small.

Two sources:
- OCR words, measured on the rendered page, so text inside images is covered too.
  Faint: WCAG contrast between the word's ink and the background just around it.
  Tiny: the height of the word's OCR line on the page in points, which includes every
  scaling (font size, matrices, image scaling). The line height is used rather than the
  word's own box, so short words such as "a" are not counted as tiny.
- PDF text flagged by the static tiny and low-contrast checks (batch 2). Skipped only
  when the same place is already reported as a hard-to-see OCR word.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from PIL import Image

from scanner.checks.context import overlap
from scanner.checks.contrast import contrast_ratio
from scanner.compare.align import RawDiff
from scanner.compare.normalize import Token, key_of, normalize_text
from scanner.compare.severity import protected_change
from scanner.config import ScannerSettings
from scanner.models import (
    BBox,
    DifferenceType,
    FindingType,
    OcrWord,
    PageOcr,
    StaticFinding,
)

RING = 0.35  # background ring width, as a share of the word height
MIN_PIXELS = 12  # words smaller than this in pixels are judged by size only
INK_PERCENTILE = 0.99


@dataclass(frozen=True)
class HardToSee:
    diff: RawDiff
    words: tuple[int, ...]  # OCR word indices (reading order) for the safe text marker


def _percentile(hist: list[int], share: float) -> int:
    total = sum(hist)
    target = share * total
    run = 0
    for value, count in enumerate(hist):
        run += count
        if run >= target:
            return value
    return len(hist) - 1


def word_contrast(image: Image.Image, box: BBox, dpi: int) -> float | None:
    """Contrast between a word's ink and the background around it, or None if too small.

    ``image`` should already be grayscale ("L"): converting a whole page per word is slow.
    """
    s = dpi / 72
    x0, y0 = math.floor(box.x0 * s), math.floor(box.y0 * s)
    x1, y1 = math.ceil(box.x1 * s), math.ceil(box.y1 * s)
    if (x1 - x0) * (y1 - y0) < MIN_PIXELS:
        return None
    pad = max(2, round((y1 - y0) * RING))
    gray = image if image.mode == "L" else image.convert("L")
    outer = gray.crop(
        (max(0, x0 - pad), max(0, y0 - pad), min(gray.width, x1 + pad), min(gray.height, y1 + pad))
    )
    inner = gray.crop((x0, y0, x1, y1))
    ring = outer.histogram()
    for v, c in enumerate(inner.histogram()):
        ring[v] -= c  # remove the word's own pixels: what is left is the ring around it
    if sum(ring) <= 0:
        return None
    bg = _percentile(ring, 0.5)
    hist = inner.histogram()
    # The ink is the 99th percentile of the distance from the background inside the box.
    # OCR boxes can be loose (a thin "1" may cover under 5% of its box), so a lower
    # percentile can miss the ink entirely. Faint text stays faint: all of its pixels are
    # close to the background.
    dist = [0] * 256
    for v, c in enumerate(hist):
        dist[abs(v - bg)] += c
    ink_dist = _percentile(dist, INK_PERCENTILE)
    ink = bg - ink_dist if bg >= 128 else bg + ink_dist
    ink = max(0, min(255, ink))
    return contrast_ratio((ink, ink, ink), (bg, bg, bg))


def _line_heights(words: list[OcrWord]) -> dict[int, float]:
    heights: dict[int, float] = {}
    for w in words:
        heights[w.line] = max(heights.get(w.line, 0.0), w.bbox.y1 - w.bbox.y0)
    return heights


def _ordered(ocr: PageOcr) -> list[OcrWord]:
    """OCR words in the same reading order used by ``compare.ocr_lines``."""
    return sorted(ocr.words, key=lambda w: w.line)


def ocr_hard_to_see(
    ocr: PageOcr, image: Image.Image, dpi: int, settings: ScannerSettings
) -> list[HardToSee]:
    words = _ordered(ocr)
    gray = image if image.mode == "L" else image.convert("L")  # once per page
    heights = _line_heights(words)
    flags: list[str | None] = []
    for w in words:
        if not key_of(w.text):
            flags.append(None)
            continue
        reasons = []
        if heights[w.line] < settings.ocr_min_word_height_pt:
            reasons.append("tiny")
        c = word_contrast(gray, w.bbox, dpi)
        if c is not None and c < settings.ocr_word_min_contrast:
            reasons.append("faint")
        flags.append(" and ".join(reasons) if reasons else None)
    out: list[HardToSee] = []
    i = 0
    while i < len(words):
        if flags[i] is None:
            i += 1
            continue
        j = i
        while (
            j + 1 < len(words) and flags[j + 1] == flags[i] and words[j + 1].line == words[i].line
        ):
            j += 1
        group = words[i : j + 1]
        tokens = tuple(
            Token(
                text=normalize_text(w.text),
                key=key_of(w.text),
                line=w.line,
                box=w.bbox,
                conf=w.conf,
                src=(i + n,),
            )
            for n, w in enumerate(group)
        )
        kinds = frozenset(protected_change([t.key for t in tokens], []))
        diff = RawDiff(
            DifferenceType.HARD_TO_SEE_TEXT, ocr.page, None, tokens, (), kinds, note=flags[i] or ""
        )
        out.append(HardToSee(diff, tuple(range(i, j + 1))))
        i = j + 1
    return out


_STATIC = {FindingType.TINY_TEXT: "tiny", FindingType.LOW_CONTRAST_TEXT: "faint"}


def static_hard_to_see(
    page: int, static: list[StaticFinding], already: list[RawDiff]
) -> list[RawDiff]:
    # Hidden-text findings at the same place are kept too: "hidden" and "hard to see"
    # say different things. Only an OCR word already flagged as hard to see is not repeated.
    taken = [
        d.box for d in already if d.box is not None and d.type == DifferenceType.HARD_TO_SEE_TEXT
    ]
    out: list[RawDiff] = []
    for f in static:
        note = _STATIC.get(f.type)
        if note is None or not f.text.strip() or f.box is None:
            continue
        if any(overlap(f.box, b) > 0 for b in taken):
            continue
        tokens = tuple(
            Token(text=part, key=key_of(part), line=0, box=f.box)
            for part in normalize_text(f.text).split()
            if key_of(part)
        )
        if not tokens:
            continue
        kinds = frozenset(protected_change([], [t.key for t in tokens]))
        out.append(
            RawDiff(DifferenceType.HARD_TO_SEE_TEXT, page, None, (), tokens, kinds, note=note)
        )
    return out
