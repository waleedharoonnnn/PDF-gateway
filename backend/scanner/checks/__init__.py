"""Static checks: independent readers of the PDF structure, run on every page.

Each check is a module with ``NAME`` and ``check(ctx) -> list[StaticFinding]``.
Findings are signals; the comparison step (batch 3) decides the verdict. A check that
raises is recorded as a ``CheckError`` and never counts as a clean result.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from scanner.checks import (
    actualtext,
    contrast,
    covered,
    fonts,
    invisible,
    layers,
    offpage,
    tiny,
)
from scanner.checks.actualtext_spans import NAME as SPANS
from scanner.checks.actualtext_spans import collect_spans
from scanner.checks.context import PageContext, build_context
from scanner.config import ScannerSettings
from scanner.extract.common import PageGeometry
from scanner.models import ActualTextSpan, BBox, CheckError, StaticFinding

if TYPE_CHECKING:
    import pikepdf
    import pypdfium2
    from PIL import Image


@dataclass(frozen=True)
class Check:
    name: str
    run: Callable[[PageContext], list[StaticFinding]]


CHECKS: tuple[Check, ...] = tuple(
    Check(m.NAME, m.check)
    for m in (invisible, tiny, offpage, contrast, covered, layers, actualtext, fonts)
)
CONTEXT = "page_objects"  # name used when the shared context itself cannot be built


def run_checks(
    ctx: PageContext, checks: tuple[Check, ...] = CHECKS
) -> tuple[list[StaticFinding], list[CheckError]]:
    findings: list[StaticFinding] = []
    errors: list[CheckError] = []
    for c in checks:
        try:
            findings.extend(c.run(ctx))
        except Exception as exc:  # one check failing is recorded, never silently skipped
            errors.append(CheckError(page=ctx.number, check=c.name, error=type(exc).__name__))
    return findings, errors


def check_page(
    page: pypdfium2.PdfPage,
    number: int,
    geo: PageGeometry,
    image: Image.Image,
    dpi: int,
    settings: ScannerSettings,
    pike_pdf: pikepdf.Pdf | None,
) -> tuple[list[StaticFinding], list[CheckError]]:
    out = check_page_with_images(page, number, geo, image, dpi, settings, pike_pdf)
    return out.findings, out.errors


@dataclass(frozen=True)
class PageChecks:
    findings: list[StaticFinding]
    errors: list[CheckError]
    image_boxes: list[BBox] | None  # None when the page objects could not be read
    actual_texts: list[ActualTextSpan] | None  # None when they could not be read


def check_page_with_images(
    page: pypdfium2.PdfPage,
    number: int,
    geo: PageGeometry,
    image: Image.Image,
    dpi: int,
    settings: ScannerSettings,
    pike_pdf: pikepdf.Pdf | None,
) -> PageChecks:
    """The static checks, plus the page's image boxes and ActualText values."""
    errors: list[CheckError] = []
    spans: list[ActualTextSpan] | None = None
    try:
        spans = collect_spans(page, number, geo)
    except Exception as exc:  # recorded: the actualtext check then fails too
        errors.append(CheckError(page=number, check=SPANS, error=type(exc).__name__))
    try:
        ctx = build_context(page, number, geo, image, dpi, settings, pike_pdf)
    except Exception as exc:
        errors.append(CheckError(page=number, check=CONTEXT, error=type(exc).__name__))
        return PageChecks([], errors, None, spans)
    ctx.actual_texts = spans
    findings, check_errors = run_checks(ctx)
    boxes = [s.box for s in ctx.shapes if s.kind == "image"]
    return PageChecks(findings, errors + check_errors, boxes, spans)
