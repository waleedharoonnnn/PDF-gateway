"""Compare what the page shows (OCR) with what each extractor returns, page by page."""

from __future__ import annotations

from dataclasses import dataclass, field

from scanner.compare.align import RawDiff, compare_tokens, order_file_lines
from scanner.compare.normalize import Token, tokens_from_lines
from scanner.config import ScannerSettings
from scanner.models import BBox, Extractor, PageExtraction, PageOcr, PageResult

Line = list[tuple[str, BBox | None, float | None]]


@dataclass
class PageComparison:
    page: int
    diffs: list[RawDiff] = field(default_factory=list)
    limit_hit: bool = False
    extractor_errors: list[Extractor] = field(default_factory=list)


def ocr_lines(ocr: PageOcr) -> list[Line]:
    lines: dict[int, Line] = {}
    for w in ocr.words:
        lines.setdefault(w.line, []).append((w.text, w.bbox, w.conf))
    return [lines[k] for k in sorted(lines)]


def extractor_lines(ex: PageExtraction) -> list[Line]:
    """Lines of the extractor's text in its own order, with word boxes when they line up."""
    split = [line.split() for line in ex.text.splitlines()]
    count = sum(len(line) for line in split)
    boxes: list[BBox] | None = None
    if ex.words is not None and len(ex.words) == count:
        boxes = [w.bbox for w in ex.words]
    out: list[Line] = []
    n = 0
    for words in split:
        line: Line = []
        for w in words:
            line.append((w, boxes[n] if boxes is not None else None, None))
            n += 1
        out.append(line)
    return out


def compare_page(page: PageResult, ocr: PageOcr, settings: ScannerSettings) -> PageComparison:
    result = PageComparison(page=page.page)
    page_lines = tokens_from_lines(ocr_lines(ocr))
    page_tokens: list[Token] = [t for line in page_lines for t in line]
    if len(page_tokens) > settings.max_compare_tokens:
        result.limit_hit = True
        return result
    for ex in page.extractions:
        if ex.error is not None:
            result.extractor_errors.append(ex.extractor)
            continue
        file_lines = tokens_from_lines(extractor_lines(ex))
        if sum(len(line) for line in file_lines) > settings.max_compare_tokens:
            result.limit_hit = True
            continue
        ordered = order_file_lines(page_lines, file_lines, settings.line_match_min_score)
        result.diffs.extend(
            compare_tokens(
                page.page, ex.extractor, page_tokens, ordered, settings.ocr_noise_min_similarity
            )
        )
    return result


def safe_text(ocr: PageOcr) -> str:
    """Text for an LLM: OCR words only, one line per OCR line."""
    return "\n".join(" ".join(text for text, _, _ in line) for line in ocr_lines(ocr))
