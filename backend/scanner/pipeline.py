"""Inspect a PDF: intake checks, then extraction and rendering in a sandboxed worker."""

from __future__ import annotations

import hashlib
import logging
import os
import warnings
from collections.abc import Callable
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any

from scanner import __version__, wire
from scanner.config import ScannerSettings, get_settings
from scanner.errors import IntakeError, RejectCode
from scanner.extract import PageGeometry, failed
from scanner.intake import OpenDocuments, check_bytes, open_documents
from scanner.limits import apply_limits
from scanner.models import Extractor, InspectResult, PageExtraction, PageInfo, PageResult
from scanner.netblock import block_network
from scanner.sandbox import run_worker

# Parser libraries can quote document bytes in their log and warning messages.
_PARSER_LOGGERS = ("pypdf", "pypdfium2", "pikepdf")


# The only environment variables the worker keeps. Everything else (DATABASE_URL, the
# Blob token, any other secret) is removed before the worker parses a byte of the file.
_WORKER_ENV = frozenset(
    {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "TZ"}
)


def scrub_environment() -> None:
    for name in list(os.environ):
        if name.upper() not in _WORKER_ENV:
            del os.environ[name]  # also unsets it for the C library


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
        decode_page=lambda data, blobs: decode_page(data, blobs, settings),
        max_blob_bytes=max_png_bytes(settings),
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


def max_png_bytes(settings: ScannerSettings) -> int:
    """The largest PNG frame accepted: an uncompressed RGB page at the pixel limit."""
    return settings.max_page_pixels * 4 + 1024 * 1024


def _blobs(page: PageResult) -> tuple[bytes, ...]:
    """A page's PNGs in a fixed order: render, second render, then each image."""
    out = [page.render.png]
    if page.render_second is not None:
        out.append(page.render_second.png)
    out.extend(image.png for image in page.images or [])
    return tuple(out)


def decode_page(data: Any, blobs: list[bytes], settings: ScannerSettings) -> PageResult:
    """Caller side: rebuild a page from the worker's JSON and PNG frames. Every field is
    validated, and every PNG is checked against its stated size and the pixel limits
    before anything decodes it. Raises on any mismatch (the sandbox fails closed)."""
    if not isinstance(data, dict):
        raise wire.ProtocolError("page is not an object")
    render = data.get("render")
    second = data.get("render_second")
    images = data.get("images")
    if not isinstance(render, dict) or not (second is None or isinstance(second, dict)):
        raise wire.ProtocolError("bad render")
    image_dicts = isinstance(images, list) and all(isinstance(i, dict) for i in images)
    if not (images is None or image_dicts):
        raise wire.ProtocolError("bad images")
    targets = [render] + ([second] if second is not None else []) + list(images or [])
    if len(targets) != len(blobs):
        raise wire.ProtocolError("wrong number of images")
    for target, png in zip(targets, blobs, strict=True):
        target["png"] = png
    page = PageResult.model_validate(data)
    renders = [page.render] + ([page.render_second] if page.render_second else [])
    for r in renders:
        wire.check_png(r.png, r.width_px, r.height_px, settings.max_page_pixels)
    for image in page.images or []:
        wire.check_png(image.png, image.width_px, image.height_px, settings.max_image_ocr_pixels)
    return page


def _worker(conn: Connection, data: bytes, settings_dump: dict[str, Any]) -> None:
    """Child-process entry point. Never raises: every outcome is sent over ``conn``."""
    try:
        scrub_environment()
        settings = ScannerSettings(**settings_dump)
        try:
            apply_limits(settings.worker_memory_mb, settings.worker_cpu_seconds)
        except Exception:
            if settings.worker_limits_required:
                raise IntakeError(
                    RejectCode.INTERNAL_ERROR, "Safety limits for the reader could not be applied."
                ) from None
        if settings.worker_block_network:
            try:
                block_network()
            except Exception:
                raise IntakeError(
                    RejectCode.INTERNAL_ERROR, "The reader's network block could not be applied."
                ) from None
        silence_parsers()
        docs = open_documents(data, settings)
        try:
            wire.send(conn, "meta", docs.page_count)
            for index in range(docs.page_count):
                page = _page(docs, index, settings)
                wire.send(conn, "page", page.model_dump(mode="json"), _blobs(page))
        finally:
            docs.close()
        wire.send(conn, "done")
    except IntakeError as exc:
        wire.send_error(conn, exc)
    except MemoryError:
        # Raised when the memory limit stops an allocation.
        wire.send_error(
            conn, IntakeError(RejectCode.MEMORY_LIMIT, "Reading the file used too much memory.")
        )
    except Exception:
        wire.send_error(conn, IntakeError(RejectCode.INTERNAL_ERROR, "The file could not be read."))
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
