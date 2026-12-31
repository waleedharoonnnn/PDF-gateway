"""Full scan: read (sandboxed), OCR every page, compare, merge, decide, safe text.

``scan_pdf`` never raises for a bad file and never returns PASSED after an error:
intake rejections, OCR failures and unexpected errors all give a BLOCKED result.
"""

from __future__ import annotations

import hashlib
import io
import time
from collections.abc import Callable
from pathlib import Path

from PIL import Image

from scanner import __version__
from scanner.cache import MemoryCache, OcrCache
from scanner.compare import compare_page
from scanner.compare.actualtext import compare_actual_texts
from scanner.compare.align import RawDiff
from scanner.compare.coverage import NOT_CHECKED_STATES, page_coverage
from scanner.compare.hidden_chars import hidden_character_diffs
from scanner.compare.image_text import image_text
from scanner.compare.merge import merge
from scanner.compare.readings import build_safe_text, compare_readings
from scanner.compare.visibility import ocr_hard_to_see, static_hard_to_see
from scanner.config import ScannerSettings, get_settings
from scanner.errors import IntakeError, RejectCode
from scanner.models import (
    NOT_CROSS_CHECKED_NOTE,
    UNSURE_BLANK_NOTE,
    CrossCheck,
    InspectResult,
    PageImage,
    PageOcr,
    PageSummary,
    Progress,
    Rejection,
    RenderedPage,
    SafeTextPage,
    ScanResult,
    ScanStep,
    Verdict,
    VerdictReason,
)
from scanner.ocr import OcrError, ocr_images, ocr_pages
from scanner.pipeline import inspect_pdf
from scanner.verdict import decide

ProgressFn = Callable[[Progress], None]
# Called once with the read pages (renders and extracted words) before OCR starts, so a
# caller can keep page images and the file's words. Exceptions from it propagate.
InspectedFn = Callable[[InspectResult], None]

_NOTES = {
    CrossCheck.OCR_ONLY: NOT_CROSS_CHECKED_NOTE,
    CrossCheck.PARTLY: NOT_CROSS_CHECKED_NOTE,
    CrossCheck.UNSURE_BLANK: UNSURE_BLANK_NOTE,
}

# Steps reported in ``ScanResult.timings``. "read" includes both renders and the
# per-image decoding in the sandboxed worker.
TIMING_STEPS = (
    "read",
    "ocr_pages",
    "ocr_images",
    "decode",
    "compare_extractors",
    "hard_to_see",
    "readings",
    "image_text",
    "actualtext",
    "coverage",
    "safe_text",
    "merge_verdict",
)

_default_cache: MemoryCache | None = None


def default_cache(settings: ScannerSettings) -> MemoryCache:
    global _default_cache
    if _default_cache is None:
        _default_cache = MemoryCache(settings.ocr_cache_entries)
    return _default_cache


def _blocked(
    data: bytes,
    code: str,
    message: str,
    start: float,
    pages: int = 0,
    digest: tuple[str, int] | None = None,
) -> ScanResult:
    sha, size = digest or (hashlib.sha256(data).hexdigest(), len(data))
    return ScanResult(
        scanner_version=__version__,
        sha256=sha,
        size_bytes=size,
        page_count=pages,
        verdict=Verdict.BLOCKED,
        reasons=[VerdictReason.REJECTED],
        rejected=Rejection(code=code, message=message),
        seconds=round(time.perf_counter() - start, 3),
    )


def _decode(render: RenderedPage) -> Image.Image:
    """Decode a render once per page; every later step reuses the image."""
    with Image.open(io.BytesIO(render.png)) as image:
        image.load()
        return image.convert("RGB") if image.mode != "RGB" else image.copy()


def scan_pdf(
    data: bytes,
    settings: ScannerSettings | None = None,
    on_progress: ProgressFn | None = None,
    cache: OcrCache | None = None,
    on_inspected: InspectedFn | None = None,
) -> ScanResult:
    settings = settings or get_settings()
    start = time.perf_counter()

    def report(step: ScanStep, done: int, total: int) -> None:
        if on_progress:
            on_progress(Progress(step=step, done=done, total=total))

    timings = dict.fromkeys(TIMING_STEPS, 0.0)

    def lap(step: str, since: float) -> float:
        now = time.perf_counter()
        timings[step] += now - since
        return now

    try:
        inspected = inspect_pdf(data, settings, on_page=lambda d, t: report(ScanStep.READING, d, t))
    except IntakeError as exc:
        return _blocked(data, exc.code.value, exc.message, start)
    except Exception:
        return _blocked(data, RejectCode.INTERNAL_ERROR.value, "The file could not be read.", start)

    pages = inspected.pages
    total = len(pages)
    t = lap("read", start)
    if on_inspected:
        on_inspected(inspected)
        t = time.perf_counter()  # the caller's time is not part of any step
    try:
        renders: list[RenderedPage] = []
        for p in pages:
            if p.render_second is None:  # fail closed: both readings are required
                raise OcrError(RejectCode.OCR_FAILED, "A page was not rendered for OCR.")
            renders.extend([p.render, p.render_second])
        readings = ocr_pages(
            inspected.sha256,
            renders,
            settings,
            cache if cache is not None else default_cache(settings),
            __version__,
            on_page=lambda d, n: report(ScanStep.OCR, d, n),
        )
        t = lap("ocr_pages", t)
        # Gap 1 extension: every image again, at its stored resolution.
        images = [im for p in pages for im in (p.images or [])]
        image_reads = ocr_images(
            inspected.sha256,
            images,
            settings,
            cache if cache is not None else default_cache(settings),
            __version__,
        )
        t = lap("ocr_images", t)
    except OcrError as exc:
        return _blocked(data, exc.code.value, exc.message, start, inspected.page_count)
    except Exception:
        return _blocked(
            data, RejectCode.OCR_FAILED.value, "OCR failed.", start, inspected.page_count
        )
    by_page: dict[int, list[tuple[PageImage, PageOcr]]] = {}
    for im, read in zip(images, image_reads, strict=True):
        by_page.setdefault(im.page, []).append((im, read))

    try:
        summaries: list[PageSummary] = []
        diffs: list[RawDiff] = []
        safe: list[SafeTextPage] = []
        ocrs = readings[0::2]
        for n, (page, ocr, second) in enumerate(
            zip(pages, ocrs, readings[1::2], strict=True), start=1
        ):
            t = time.perf_counter()
            comparison = compare_page(page, ocr, settings)
            page_diffs = list(comparison.diffs)
            page_diffs.extend(hidden_character_diffs(page))
            t = lap("compare_extractors", t)
            # Gap 1: text a person may miss (OCR words, also inside images, and PDF text).
            # Both readings are checked: small print may only be read at the higher DPI.
            if page.render_second is None:  # checked above; never compare half a page
                raise RuntimeError("second render missing")
            image = _decode(page.render)
            image_second = _decode(page.render_second)
            t = lap("decode", t)
            hard = ocr_hard_to_see(ocr, image, page.render.dpi, settings)
            hard_second = ocr_hard_to_see(second, image_second, page.render_second.dpi, settings)
            page_diffs.extend(h.diff for h in hard)
            page_diffs.extend(h.diff for h in hard_second)
            page_diffs.extend(static_hard_to_see(page.page, page.static_findings, page_diffs))
            t = lap("hard_to_see", t)
            # Gap 1: the two OCR readings must agree.
            uncertain = compare_readings(
                ocr,
                second,
                settings.ocr_noise_min_similarity,
                settings.line_match_min_score,
                settings.ocr_noise_max_conf,
            )
            t = lap("readings", t)
            for im, read in by_page.get(page.page, []):
                found = image_text(ocr, second, im, read, image, page.render.dpi, settings)
                page_diffs.extend(found.hard)
                uncertain.extend(found.uncertain)
            page_diffs.extend(u.diff for u in uncertain)
            t = lap("image_text", t)
            # Gap 3: every ActualText value against the words OCR reads at its place.
            # When the values could not be read, a check error already needs review.
            labels = compare_actual_texts(page.actual_texts or [], ocr, second, settings)
            page_diffs.extend(labels.diffs)
            t = lap("actualtext", t)
            # Gap 2: text with nothing in the file to compare against is not a difference,
            # but the page is marked as not cross-checked (never PASSED).
            coverage = page_coverage(page_diffs, page, ocr, second, image, settings)
            diffs.extend(coverage.diffs)
            unchecked = coverage.state in NOT_CHECKED_STATES
            t = lap("coverage", t)
            hard_marks: dict[int, str] = {}
            for h in hard:
                hard_marks[h.words[0]] = h.diff.page_text
                hard_marks.update(dict.fromkeys(h.words[1:], ""))
            text, n_uncertain, n_hard = build_safe_text(ocr, uncertain, hard_marks)
            safe.append(
                SafeTextPage(
                    page=page.page,
                    text=text,
                    uncertain=n_uncertain,
                    hard_to_see=n_hard,
                    cross_checked=not unchecked,
                )
            )
            conf = ocr.mean_conf
            summaries.append(
                PageSummary(
                    page=page.page,
                    differences=0,  # filled in after merging
                    ocr_mean_conf=None if conf is None else round(conf, 2),
                    low_confidence=conf is not None and conf < settings.ocr_min_page_conf,
                    compare_limit=comparison.limit_hit,
                    extractor_errors=comparison.extractor_errors,
                    static_findings=page.static_findings,
                    check_errors=page.check_errors,
                    cross_check=coverage.state,
                    unchecked_boxes=coverage.unchecked_boxes,
                    note=_NOTES.get(coverage.state),
                    actualtext_unchecked=labels.unchecked,
                )
            )
            lap("safe_text", t)
            report(ScanStep.COMPARING, n, total)
        t = time.perf_counter()
        static = {p.page: p.static_findings for p in pages}
        findings = merge(diffs, static)
        for s in summaries:
            s.differences = sum(1 for f in findings if s.page in f.pages)
        verdict, reasons = decide(inspected.page_count, summaries, findings)
        lap("merge_verdict", t)
    except Exception:
        return _blocked(
            data,
            RejectCode.INTERNAL_ERROR.value,
            "The file could not be compared.",
            start,
            inspected.page_count,
        )
    report(ScanStep.DONE, total, total)
    return ScanResult(
        scanner_version=__version__,
        sha256=inspected.sha256,
        size_bytes=inspected.size_bytes,
        page_count=inspected.page_count,
        verdict=verdict,
        reasons=reasons,
        findings=findings,
        pages=summaries,
        safe_text=safe,
        seconds=round(time.perf_counter() - start, 3),
        timings={k: round(v, 4) for k, v in timings.items()},
    )


def scan_file(
    path: Path,
    settings: ScannerSettings | None = None,
    on_progress: ProgressFn | None = None,
    cache: OcrCache | None = None,
    on_inspected: InspectedFn | None = None,
) -> ScanResult:
    settings = settings or get_settings()
    size = path.stat().st_size
    if size > settings.max_file_bytes:  # do not read a huge file into memory
        sha = hashlib.sha256()
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                sha.update(chunk)
        return _blocked(
            b"",
            RejectCode.TOO_LARGE.value,
            f"The file is larger than {settings.max_file_mb:g} MB.",
            time.perf_counter(),
            digest=(sha.hexdigest(), size),
        )
    return scan_pdf(path.read_bytes(), settings, on_progress, cache, on_inspected)
