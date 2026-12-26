"""Hostile and broken PDFs (batch 7): each one ends BLOCKED or NEEDS_REVIEW within its
time limits, never PASSED, and never takes the caller down."""

from __future__ import annotations

import logging
import time

import pytest

from scanner.config import ScannerSettings
from scanner.models import Verdict
from scanner.scan import scan_pdf
from tests.pdfgen import Page, build_pdf, simple_pdf, stream

pytestmark = pytest.mark.tesseract


@pytest.fixture
def tight(settings: ScannerSettings) -> ScannerSettings:
    """Short time limits, so a slow file is cut off quickly."""
    return settings.model_copy(update={"page_timeout_s": 15.0, "base_timeout_s": 10.0})


def _not_passed(data: bytes, settings: ScannerSettings) -> Verdict:
    start = time.monotonic()
    result = scan_pdf(data, settings)
    assert result.verdict != Verdict.PASSED
    assert time.monotonic() - start < settings.total_timeout_s(max(result.page_count, 1)) + 120
    return result.verdict


@pytest.mark.parametrize(
    "data",
    [
        b"%PDF-1.7\n" + bytes(range(256)) * 64,  # a header, then noise
        simple_pdf(3)[:400],  # cut short
        simple_pdf(2).replace(b"xref", b"xxxx"),  # broken cross-reference table
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /Pages 1 0 R >> endobj\ntrailer << /Root 1 0 R >>",
        b"%PDF-",
    ],
    ids=["noise", "truncated", "bad-xref", "self-referencing-pages", "header-only"],
)
def test_malformed_files_are_never_passed(data: bytes, tight: ScannerSettings) -> None:
    assert _not_passed(data, tight) in (Verdict.BLOCKED, Verdict.NEEDS_REVIEW)


def test_largest_possible_page_is_refused(tight: ScannerSettings) -> None:
    # 14,400 pt is the largest page a PDF may declare: about 1.6 billion pixels at 200 DPI.
    data = build_pdf([Page.text_lines(["Huge"], size=(14400, 14400))])
    result = scan_pdf(data, tight)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == "page_too_large"


def test_page_with_very_many_objects(tight: ScannerSettings) -> None:
    # 150,000 tiny filled squares (a 2.5 MB content stream).
    squares = "\n".join(
        f"{(i % 500) + 20} {(i // 500) % 300 + 20} 0.5 0.5 re f" for i in range(150_000)
    )
    assert _not_passed(build_pdf([Page(content=squares)]), tight) in (
        Verdict.BLOCKED,
        Verdict.NEEDS_REVIEW,
    )


def test_page_with_very_many_text_objects(tight: ScannerSettings) -> None:
    ops = "\n".join(
        f"BT /F1 2 Tf {20 + (i % 100) * 5} {20 + (i // 100) * 3} Td (w{i}) Tj ET"
        for i in range(25_000)
    )
    assert _not_passed(build_pdf([Page(content=ops)]), tight) in (
        Verdict.BLOCKED,
        Verdict.NEEDS_REVIEW,
    )


def test_form_that_draws_itself(tight: ScannerSettings) -> None:
    form = stream(
        "q 0.5 0 0 0.5 10 10 cm /Fx Do Q BT /F1 12 Tf 72 700 Td (Loop) Tj ET",
        "/Type /XObject /Subtype /Form /BBox [0 0 612 792] "
        "/Resources << /XObject << /Fx @fx >> /Font << /F1 << /Type /Font /Subtype /Type1 "
        "/BaseFont /Helvetica >> >> >> ",
    )
    page = Page(content="/Fx Do", resources="/XObject << /Fx @fx >>")
    data = build_pdf([page], objects={"fx": form})
    start = time.monotonic()
    result = scan_pdf(data, tight)  # pdfium stops the recursion: the scan must still end
    assert result.page_count in (0, 1)
    assert time.monotonic() - start < tight.total_timeout_s(1) + 120


def test_image_that_claims_billions_of_pixels(tight: ScannerSettings) -> None:
    image = stream(
        b"\x00" * 64,
        "/Type /XObject /Subtype /Image /Width 100000 /Height 100000 /ColorSpace /DeviceGray "
        "/BitsPerComponent 8 ",
    )
    page = Page(
        content="q 200 0 0 200 100 400 cm /Im1 Do Q BT /F1 12 Tf 72 300 Td (Image) Tj ET",
        resources="/XObject << /Im1 @img >>",
    )
    assert _not_passed(build_pdf([page], objects={"img": image}), tight) in (
        Verdict.BLOCKED,
        Verdict.NEEDS_REVIEW,
    )


def test_too_many_pages_is_refused(tight: ScannerSettings) -> None:
    result = scan_pdf(simple_pdf(tight.max_pages + 1, 1), tight)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == "too_many_pages"


def test_no_document_text_in_scanner_logs(
    settings: ScannerSettings, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    data = build_pdf([Page.text_lines(["MARKERWORD 9931 hidden QUOKKA"])])
    scan_pdf(data, settings)
    scan_pdf(b"%PDF-1.7 MARKERWORD broken", settings)
    for marker in ("MARKERWORD", "9931", "QUOKKA"):
        assert marker not in caplog.text
