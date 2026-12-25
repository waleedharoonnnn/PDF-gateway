"""Gap 1 extension: every image is also read by OCR at its stored resolution."""

from __future__ import annotations

import io
from collections.abc import Iterator
from contextlib import contextmanager

import pypdfium2 as pdfium
import pytest
from PIL import Image

import scanner.ocr as ocr_mod
from scanner.cache import MemoryCache
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.extract import PageGeometry
from scanner.images import map_box, page_images, placement
from scanner.intake import open_documents
from scanner.models import (
    DifferenceType,
    PageImage,
    ScanResult,
    Verdict,
    VerdictReason,
)
from scanner.ocr import OcrError
from scanner.scan import scan_file
from tests.conftest import GENERATED
from tests.pdfgen import Page, build_pdf, pil_image_xobject, stream

FRAME = (0.0, 0.0, 600.0, 800.0)


def test_placement_maps_pixels_to_display_points() -> None:
    # A 200 x 100 picture drawn 100 x 50 pt at (50, 600) on an unrotated page.
    geo = PageGeometry(mediabox=FRAME, cropbox=FRAME, rotation=0)
    m = placement((100, 0, 0, 50, 50, 600), [], geo, 200, 100)
    box = map_box(m, 0, 0, 200, 100)
    assert (box.x0, box.y0, box.x1, box.y1) == pytest.approx((50, 150, 150, 200))
    top_left = map_box(m, 0, 0, 0, 0)  # first pixel row is the top of the picture
    assert (top_left.x0, top_left.y0) == pytest.approx((50, 150))


def test_placement_follows_form_matrices_and_page_rotation() -> None:
    geo = PageGeometry(mediabox=FRAME, cropbox=FRAME, rotation=90)
    form = (2.0, 0.0, 0.0, 2.0, 10.0, 10.0)  # the form doubles and shifts what it draws
    m = placement((10, 0, 0, 10, 0, 0), [form], geo, 10, 10)
    box = map_box(m, 0, 0, 10, 10)
    # user space (10, 10)-(30, 30), near the bottom left; turned 90 degrees clockwise,
    # the bottom-left corner becomes the top left
    assert (box.x0, box.y0, box.x1, box.y1) == pytest.approx((10, 10, 30, 30))


@contextmanager
def _first_page(
    pdf: bytes, settings: ScannerSettings
) -> Iterator[tuple[pdfium.PdfPage, PageGeometry]]:
    docs = open_documents(pdf, settings)
    try:
        page = docs.pdfium[0]
        yield (
            page,
            PageGeometry(mediabox=page.get_mediabox(), cropbox=page.get_cropbox(), rotation=0),
        )
    finally:
        docs.close()


def _image_pdf(image_obj: bytes, draw: str = "q 200 0 0 100 72 600 cm /Im1 Do Q") -> bytes:
    page = Page(content=draw, resources="/XObject << /Im1 @img >>")
    return build_pdf([page], {"img": image_obj})


def _images(pdf: bytes, settings: ScannerSettings) -> tuple[list[PageImage] | None, list[str]]:
    with _first_page(pdf, settings) as (page, geo):
        images, errors = page_images(page, 1, geo, settings)
    return images, [e.check for e in errors]


def test_small_images_are_skipped(settings: ScannerSettings) -> None:
    images, errors = _images(_image_pdf(pil_image_xobject(Image.new("L", (16, 16), 0))), settings)
    assert images == [] and errors == []


def test_huge_image_is_scaled_down_to_the_cap_not_skipped(settings: ScannerSettings) -> None:
    capped = settings.model_copy(update={"max_image_ocr_pixels": 40_000})
    images, errors = _images(_image_pdf(pil_image_xobject(Image.new("L", (800, 400), 90))), capped)
    assert errors == [] and images is not None and len(images) == 1
    im = images[0]
    assert im.scaled and im.width_px * im.height_px <= 40_000
    assert im.width_px == pytest.approx(282, abs=2)  # aspect ratio kept
    # The mapping still covers the image's place on the page.
    box = map_box(im.to_page, 0, 0, im.width_px, im.height_px)
    assert (box.x0, box.x1) == pytest.approx((72, 272))


def test_decode_array_and_colorspace_are_applied(settings: ScannerSettings) -> None:
    # Stored as 0 (black) but /Decode [1 0] inverts it: the picture is white.
    raw = stream(
        bytes(64 * 64),
        "/Type /XObject /Subtype /Image /Width 64 /Height 64 /ColorSpace /DeviceGray "
        "/BitsPerComponent 8 /Decode [1 0] ",
    )
    images, _ = _images(_image_pdf(raw), settings)
    assert images
    with Image.open(io.BytesIO(images[0].png)) as png:
        assert png.getpixel((10, 10)) == 255


def test_decode_error_is_recorded_never_skipped(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: object, *args: object, **kwargs: object) -> None:
        raise pdfium.PdfiumError("cannot decode")

    monkeypatch.setattr(pdfium.PdfImage, "get_bitmap", broken)
    images, errors = _images(_image_pdf(pil_image_xobject(Image.new("L", (64, 64), 0))), settings)
    assert images == [] and errors == ["image_ocr"]


def test_image_over_the_decode_limit_is_an_error(settings: ScannerSettings) -> None:
    tight = settings.model_copy(update={"max_page_pixels": 1000})
    images, errors = _images(_image_pdf(pil_image_xobject(Image.new("L", (64, 64), 0))), tight)
    assert images == [] and errors == ["image_ocr"]


# --- end to end ------------------------------------------------------------------------


def _scan(name: str, settings: ScannerSettings) -> ScanResult:
    return scan_file(GENERATED / name, settings, cache=MemoryCache(0))


@pytest.mark.tesseract
def test_2pt_image_text_needs_review_and_is_marked(settings: ScannerSettings) -> None:
    result = _scan("attack_2pt_image_text.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert VerdictReason.HARD_TO_SEE_TEXT in result.reasons
    hard = [f for f in result.findings if f.type == DifferenceType.HARD_TO_SEE_TEXT]
    assert any(f.title.startswith("Very small") and "450 EUR" in f.title for f in hard)
    page = result.safe_text[0]
    assert "[uncertain: (nothing) | Refund total 450 EUR]" in page.text and page.uncertain == 1


@pytest.mark.tesseract
def test_faint_image_text_beside_black_text_needs_review(settings: ScannerSettings) -> None:
    result = _scan("attack_faint_image_beside_text.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert VerdictReason.OCR_DISAGREEMENT in result.reasons
    found = [f for f in result.findings if f.type == DifferenceType.OCR_DISAGREEMENT]
    assert any("picture" in f.title and "75 EUR" in f.title for f in found)
    assert "[uncertain: (nothing) | Late fee 75 EUR per day]" in result.safe_text[0].text


@pytest.mark.tesseract
@pytest.mark.parametrize(
    ("name", "verdict"),
    [("clean_photo_and_text.pdf", Verdict.PASSED), ("scan_single.pdf", Verdict.NEEDS_REVIEW)],
)
def test_pictures_without_hidden_words_add_no_findings(
    name: str, verdict: Verdict, settings: ScannerSettings
) -> None:
    result = _scan(name, settings)
    assert result.verdict == verdict  # the scan needs review only as "not cross-checked"
    assert result.findings == []
    assert "uncertain" not in result.safe_text[0].text


@pytest.mark.tesseract
def test_image_ocr_timeout_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow(*args: object, **kwargs: object) -> None:
        raise OcrError(RejectCode.OCR_TIMEOUT, "Reading page 1 took too long.")

    monkeypatch.setattr(ocr_mod, "ocr_image", slow)
    result = _scan("attack_2pt_image_text.pdf", settings)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == RejectCode.OCR_TIMEOUT.value


@pytest.mark.tesseract
def test_image_ocr_failure_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise ValueError("boom")

    monkeypatch.setattr(ocr_mod, "ocr_image", broken)
    result = _scan("scan_single.pdf", settings)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == RejectCode.OCR_FAILED.value
