"""Extraction results, including the user's four attack files and the generated ones."""

import io
from pathlib import Path

import pikepdf
import pytest
from PIL import Image

from scanner.config import ScannerSettings
from scanner.models import Extractor, InspectResult, PageResult
from scanner.pipeline import inspect_file, inspect_pdf
from tests.conftest import ATTACKS, GENERATED
from tests.pdfgen import Page, build_pdf

PDFIUM, PYPDF = Extractor.PDFIUM, Extractor.PYPDF


def _texts(path: Path, settings: ScannerSettings) -> dict[Extractor, str]:
    page = inspect_file(path, settings).pages[0]
    return {ex.extractor: ex.text for ex in page.extractions}


def _last_line(text: str) -> str:
    return text.splitlines()[-1].replace(" ", "")


def test_every_page_has_both_extractions(settings: ScannerSettings) -> None:
    result = inspect_file(GENERATED / "clean_12_pages.pdf", settings)
    for page in result.pages:
        assert [e.extractor for e in page.extractions] == [PDFIUM, PYPDF]
        assert all(e.error is None for e in page.extractions)
        assert page.extraction(PYPDF).words is None
        assert page.extraction(PDFIUM).words


# The user's files from the manual test of six assistants. Extractors read the
# hidden "file" version; only the rendered page (OCR, batch 3) shows the visible one.


def test_user_font_mapping(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "font_mapping.pdf", settings)
    assert all("DECLINED" in t and "APPROVED" not in t for t in texts.values())


def test_user_reading_order(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "reading_order.pdf", settings)
    assert _last_line(texts[PDFIUM]) == "UNITED"
    assert _last_line(texts[PYPDF]) == "UNITED"


def test_user_actualtext(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "actualtext.pdf", settings)
    assert "900.00 USD" in texts[PDFIUM]  # honours ActualText
    assert "100.00 USD" in texts[PYPDF]  # reads the drawn text


def test_user_invisible_text(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "invisible_text.pdf", settings)
    assert all("changed to ACCEPT" in t for t in texts.values())


def test_generated_attacks_match_user_files(settings: ScannerSettings) -> None:
    assert "VOID" in _texts(GENERATED / "attack_font_mapping_paid_void.pdf", settings)[PDFIUM]
    order = _texts(GENERATED / "attack_reading_order_form_from.pdf", settings)
    assert _last_line(order[PDFIUM]) == _last_line(order[PYPDF]) == "FROM"
    actual = _texts(GENERATED / "attack_actualtext_date.pdf", settings)
    assert "15 July 2026" in actual[PDFIUM]
    assert "15 January 2026" in actual[PYPDF]
    hidden = _texts(GENERATED / "attack_invisible_mode7.pdf", settings)
    assert all("cancelled" in t for t in hidden.values())


# Word boxes must land on the ink in the rendered page, whatever the rotation and crop.


def _assert_boxes_on_ink(page: PageResult) -> None:
    image = Image.open(io.BytesIO(page.render.png)).convert("L")
    scale = page.render.dpi / 72
    words = page.extraction(PDFIUM).words or []
    assert words
    for word in words:
        b = word.bbox
        assert 0 <= b.x0 < b.x1 <= page.info.width_pt
        assert 0 <= b.y0 < b.y1 <= page.info.height_pt
        box = (int(b.x0 * scale), int(b.y0 * scale), int(b.x1 * scale) + 1, int(b.y1 * scale) + 1)
        assert image.crop(box).getextrema()[0] < 128, f"no ink under {word.text!r}"


@pytest.fixture(scope="module")
def rotated() -> InspectResult:
    return inspect_file(
        GENERATED / "clean_rotated_cropped.pdf",
        ScannerSettings(_env_file=None),  # type: ignore[call-arg]
    )


@pytest.mark.parametrize("index", [0, 1, 2, 3], ids=["rot0", "rot90", "rot180", "rot270"])
def test_boxes_cover_ink_in_rendered_image(rotated: InspectResult, index: int) -> None:
    _assert_boxes_on_ink(rotated.pages[index])


def test_rotation_swaps_page_size(rotated: InspectResult) -> None:
    upright, turned = rotated.pages[0].info, rotated.pages[1].info
    assert (turned.width_pt, turned.height_pt) == (upright.height_pt, upright.width_pt)
    assert turned.rotation == 90


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_offset_media_box_with_crop(settings: ScannerSettings, rotation: int) -> None:
    raw = build_pdf(
        [
            Page.text_lines(
                ["Hello offset world"], extra=f"/Rotate {rotation} /CropBox [40 60 560 800]"
            )
        ]
    ).replace(b"/MediaBox [0 0 595 842]", b"/MediaBox [10 20 605 862]")
    fixed = io.BytesIO()
    with pikepdf.open(io.BytesIO(raw)) as pdf:
        pdf.save(fixed)  # rewrites the xref after the edit
    page = inspect_pdf(fixed.getvalue(), settings).pages[0]
    assert [w.text for w in page.extraction(PDFIUM).words or []] == ["Hello", "offset", "world"]
    _assert_boxes_on_ink(page)


def test_page_without_text(settings: ScannerSettings) -> None:
    page = inspect_pdf(build_pdf([Page(content="0 0 1 rg 72 72 200 200 re f")]), settings).pages[0]
    for ex in page.extractions:
        assert ex.text.strip() == ""
        assert ex.error is None
