"""Full scan: read (sandboxed), OCR every page, compare, merge, decide, safe text.

``scan_pdf`` never raises for a bad file and never returns PASSED after an error:
intake rejections, OCR failures and unexpected errors all give a BLOCKED result.
"""

from __future__ import annotations

import hashlib
import time
from collections.abc import Callable
from pathlib import Path

from scanner import __version__
from scanner.cache import MemoryCache, OcrCache
from scanner.compare import compare_page, safe_text
from scanner.compare.merge import merge
from scanner.config import ScannerSettings, get_settings
from scanner.errors import IntakeError, RejectCode
from scanner.models import (
    PageSummary,
    Progress,
    Rejection,
    SafeTextPage,
    ScanResult,
    ScanStep,
    Verdict,
    VerdictReason,
)
from scanner.ocr import OcrError, ocr_pages
from scanner.pipeline import inspect_pdf
from scanner.verdict import decide

ProgressFn = Callable[[Progress], None]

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


def scan_pdf(
    data: bytes,
    settings: ScannerSettings | None = None,
    on_progress: ProgressFn | None = None,
    cache: OcrCache | None = None,
) -> ScanResult:
    settings = settings or get_settings()
    start = time.perf_counter()

    def report(step: ScanStep, done: int, total: int) -> None:
        if on_progress:
            on_progress(Progress(step=step, done=done, total=total))

    try:
        inspected = inspect_pdf(data, settings, on_page=lambda d, t: report(ScanStep.READING, d, t))
    except IntakeError as exc:
        return _blocked(data, exc.code.value, exc.message, start)
    except Exception:
        return _blocked(data, RejectCode.INTERNAL_ERROR.value, "The file could not be read.", start)

    pages = inspected.pages
    total = len(pages)
    try:
        ocrs = ocr_pages(
            inspected.sha256,
            [p.render for p in pages],
            settings,
            cache if cache is not None else default_cache(settings),
            __version__,
            on_page=lambda d, t: report(ScanStep.OCR, d, t),
        )
    except OcrError as exc:
        return _blocked(data, exc.code.value, exc.message, start, inspected.page_count)
    except Exception:
        return _blocked(
            data, RejectCode.OCR_FAILED.value, "OCR failed.", start, inspected.page_count
        )

    try:
        summaries: list[PageSummary] = []
        diffs = []
        for n, (page, ocr) in enumerate(zip(pages, ocrs, strict=True), start=1):
            comparison = compare_page(page, ocr, settings)
            diffs.extend(comparison.diffs)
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
                )
            )
            report(ScanStep.COMPARING, n, total)
        static = {p.page: p.static_findings for p in pages}
        findings = merge(diffs, static)
        for s in summaries:
            s.differences = sum(1 for f in findings if s.page in f.pages)
        verdict, reasons = decide(inspected.page_count, summaries, findings)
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
        safe_text=[SafeTextPage(page=o.page, text=safe_text(o)) for o in ocrs],
        seconds=round(time.perf_counter() - start, 3),
    )


def scan_file(
    path: Path,
    settings: ScannerSettings | None = None,
    on_progress: ProgressFn | None = None,
    cache: OcrCache | None = None,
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
    return scan_pdf(path.read_bytes(), settings, on_progress, cache)
