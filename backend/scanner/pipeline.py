"""Inspect a PDF: intake checks, then extraction and rendering in a sandboxed worker."""

from __future__ import annotations

import hashlib
import logging
import warnings
from collections.abc import Callable
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from scanner import __version__
from scanner.config import ScannerSettings, get_settings
from scanner.errors import IntakeError, RejectCode
from scanner.extract import PageGeometry, failed
from scanner.intake import OpenDocuments, check_bytes, open_documents
from scanner.limits import apply_limits
from scanner.models import Extractor, InspectResult, PageExtraction, PageInfo, PageResult
from scanner.sandbox import run_worker

# Parser libraries can quote document bytes in their log and warning messages.
_PARSER_LOGGERS = ("pypdf", "pypdfium2", "pikepdf")


def silence_parsers() -> None:
    for name in _PARSER_LOGGERS:
        logging.getLogger(name).disabled = True
    warnings.simplefilter("ignore")


def inspect_pdf(
    data: bytes,
    settings: ScannerSettings | None = None,
    on_page: Callable[[int, int], None] | None = None,
) -> InspectResult:
    """Inspect ``data``. Raises ``IntakeError`` for any file that cannot be read safely."""
    settings = settings or get_settings()
    check_bytes(data, settings)
    page_count, pages = run_worker(
        _worker,
        (data, settings.model_dump()),
        base_timeout_s=settings.base_timeout_s,
        page_timeout_s=settings.page_timeout_s,
        total_timeout=settings.total_timeout_s,
        on_page=on_page,
    )
    return InspectResult(
        scanner_version=__version__,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        page_count=page_count,
        pages=pages,
    )


def inspect_file(path: Path, settings: ScannerSettings | None = None) -> InspectResult:
    settings = settings or get_settings()
    size = path.stat().st_size
    if size > settings.max_file_bytes:  # do not read a huge file into memory
        raise IntakeError(
            RejectCode.TOO_LARGE, f"The file is larger than {settings.max_file_mb:g} MB."
        )
    return inspect_pdf(path.read_bytes(), settings)


def _worker(conn: Connection, data: bytes, settings_dump: dict[str, Any]) -> None:
    """Child-process entry point. Never raises: every outcome is sent over ``conn``."""
    try:
        settings = ScannerSettings(**settings_dump)
        try:
            apply_limits(settings.worker_memory_mb, settings.worker_cpu_seconds)
        except Exception:
            if settings.worker_limits_required:
                raise IntakeError(
                    RejectCode.INTERNAL_ERROR, "Safety limits for the reader could not be applied."
                ) from None
        silence_parsers()
        docs = open_documents(data, settings)
        try:
            conn.send(("meta", docs.page_count))
            for index in range(docs.page_count):
                conn.send(("page", _page(docs, index, settings)))
        finally:
            docs.close()
        conn.send(("done",))
    except IntakeError as exc:
        conn.send(("error", exc))
    except MemoryError:
        # Raised when the memory limit stops an allocation.
        conn.send(
            (
                "error",
                IntakeError(RejectCode.MEMORY_LIMIT, "Reading the file used too much memory."),
            )
        )
    except Exception:
        conn.send(("error", IntakeError(RejectCode.INTERNAL_ERROR, "The file could not be read.")))
    finally:
        conn.close()


def _page(docs: OpenDocuments, index: int, settings: ScannerSettings) -> PageResult:
    from scanner.checks import check_page_with_images
    from scanner.extract import pdfium as pdfium_ex
    from scanner.extract import pypdf_ as pypdf_ex
    from scanner.images import page_images
    from scanner.render import render_page

    number = index + 1
    page = docs.pdfium[index]
    try:
        geo = PageGeometry(
            mediabox=page.get_mediabox(),
            cropbox=page.get_cropbox(),
            rotation=page.get_rotation() % 360,
        )
        width, height = page.get_size()
        info = PageInfo(page=number, width_pt=width, height_pt=height, rotation=geo.rotation)
        extractions: list[PageExtraction] = []
        runners: tuple[tuple[Extractor, Callable[[], PageExtraction]], ...] = (
            (Extractor.PDFIUM, lambda: pdfium_ex.extract_page(page, number, geo)),
            (Extractor.PYPDF, lambda: pypdf_ex.extract_page(docs.pypdf.pages[index], number)),
        )
        for extractor, run in runners:
            try:
                extractions.append(run())
            except Exception as exc:  # one extractor failing is recorded, not fatal
                extractions.append(failed(number, extractor, exc))
        render, image = render_page(page, number, settings.render_dpi, settings.max_page_pixels)
        second, _ = render_page(page, number, settings.ocr_second_dpi, settings.max_page_pixels)
        checks = check_page_with_images(
            page, number, geo, image, settings.render_dpi, settings, docs.pike
        )
        images, image_errors = page_images(page, number, geo, settings)
    finally:
        page.close()
    return PageResult(
        page=number,
        info=info,
        extractions=extractions,
        render=render,
        render_second=second,
        static_findings=checks.findings,
        check_errors=checks.errors + image_errors,
        image_boxes=checks.image_boxes,
        images=images,
        actual_texts=checks.actual_texts,
    )
