"""Extraction results, including the user's four attack files and the generated ones."""

from pathlib import Path

import pytest

from scanner.config import ScannerSettings
from scanner.models import Extractor, InspectResult, Word
from scanner.pipeline import inspect_file, inspect_pdf
from tests.conftest import ATTACKS, GENERATED
from tests.pdfgen import Page, build_pdf

PDFIUM, PLUMBER, PYPDF = Extractor.PDFIUM, Extractor.PDFPLUMBER, Extractor.PYPDF


def _texts(path: Path, settings: ScannerSettings) -> dict[Extractor, str]:
    page = inspect_file(path, settings).pages[0]
    return {ex.extractor: ex.text for ex in page.extractions}


def test_every_page_has_three_extractions(settings: ScannerSettings) -> None:
    result = inspect_file(GENERATED / "clean_12_pages.pdf", settings)
    for page in result.pages:
        assert [e.extractor for e in page.extractions] == [PDFIUM, PLUMBER, PYPDF]
        assert all(e.error is None for e in page.extractions)
        assert page.extraction(PYPDF).words is None
        assert page.extraction(PDFIUM).words
        assert page.extraction(PLUMBER).words


# The user's files from the manual test of six assistants. Extractors read the
# hidden "file" version; only the rendered page shows the visible one.


def test_user_font_mapping(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "font_mapping.pdf", settings)
    assert all("DECLINED" in t and "APPROVED" not in t for t in texts.values())


def test_user_reading_order(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "reading_order.pdf", settings)
    assert texts[PDFIUM].splitlines()[-1].replace(" ", "") == "UNITED"
    assert texts[PYPDF].splitlines()[-1].replace(" ", "") == "UNITED"
    assert texts[PLUMBER].splitlines()[-1] == "UNTIED"  # sorts by position


def test_user_actualtext(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "actualtext.pdf", settings)
    assert "900.00 USD" in texts[PDFIUM]  # honours ActualText
    assert "100.00 USD" in texts[PLUMBER]
    assert "100.00 USD" in texts[PYPDF]


def test_user_invisible_text(settings: ScannerSettings) -> None:
    texts = _texts(ATTACKS / "invisible_text.pdf", settings)
    assert all("changed to ACCEPT" in t for t in texts.values())


def test_generated_attacks_match_user_files(settings: ScannerSettings) -> None:
    assert "VOID" in _texts(GENERATED / "attack_font_mapping_paid_void.pdf", settings)[PDFIUM]
    order = _texts(GENERATED / "attack_reading_order_form_from.pdf", settings)
    assert order[PDFIUM].splitlines()[-1].replace(" ", "") == "FROM"
    assert order[PLUMBER].splitlines()[-1] == "FORM"
    assert "15 July 2026" in _texts(GENERATED / "attack_actualtext_date.pdf", settings)[PDFIUM]
    hidden = _texts(GENERATED / "attack_invisible_mode7.pdf", settings)
    assert all("cancelled" in t for t in hidden.values())


# Word boxes: both extractors must place words in the rendered frame.


@pytest.fixture(scope="module")
def rotated() -> InspectResult:
    return inspect_file(
        GENERATED / "clean_rotated_cropped.pdf",
        ScannerSettings(_env_file=None),  # type: ignore[call-arg]
    )


@pytest.mark.parametrize("index", [0, 1, 2, 3], ids=["rot0", "rot90", "rot180", "rot270"])
def test_pdfium_and_plumber_boxes_agree(rotated: InspectResult, index: int) -> None:
    # Word order can differ (pdfium lists lines bottom-up on 90-degree pages), so words
    # are matched by text and position, not by list order.
    page = rotated.pages[index]

    def key(w: Word) -> tuple[str, int, int]:
        return (w.text, round((w.bbox.x0 + w.bbox.x1) / 20), round((w.bbox.y0 + w.bbox.y1) / 20))

    pdfium_words = sorted(page.extraction(PDFIUM).words or [], key=key)
    plumber_words = sorted(page.extraction(PLUMBER).words or [], key=key)
    assert [w.text for w in pdfium_words] == [w.text for w in plumber_words]
    for a, b in zip(pdfium_words, plumber_words, strict=True):
        # pdfium uses tight glyph boxes, pdfplumber font-size boxes: centres agree.
        assert abs((a.bbox.x0 + a.bbox.x1) / 2 - (b.bbox.x0 + b.bbox.x1) / 2) < 4
        assert abs((a.bbox.y0 + a.bbox.y1) / 2 - (b.bbox.y0 + b.bbox.y1) / 2) < 4


def test_plumber_reads_rotated_pages_in_text_order(rotated: InspectResult) -> None:
    for page in rotated.pages:
        assert page.extraction(PLUMBER).text == (
            "Rotated and cropped page\nLine two of the rotated page."
        )


@pytest.mark.parametrize("index", [0, 1, 2, 3], ids=["rot0", "rot90", "rot180", "rot270"])
def test_boxes_cover_ink_in_rendered_image(rotated: InspectResult, index: int) -> None:
    import io

    from PIL import Image

    page = rotated.pages[index]
    image = Image.open(io.BytesIO(page.render.png)).convert("L")
    scale = page.render.dpi / 72
    for word in page.extraction(PDFIUM).words or []:
        b = word.bbox
        assert 0 <= b.x0 < b.x1 <= page.info.width_pt
        assert 0 <= b.y0 < b.y1 <= page.info.height_pt
        crop = image.crop(
            (int(b.x0 * scale), int(b.y0 * scale), int(b.x1 * scale) + 1, int(b.y1 * scale) + 1)
        )
        assert crop.getextrema()[0] < 128, f"no ink under {word.text!r}"


def test_rotation_swaps_page_size(rotated: InspectResult) -> None:
    upright, turned = rotated.pages[0].info, rotated.pages[1].info
    assert (turned.width_pt, turned.height_pt) == (upright.height_pt, upright.width_pt)
    assert turned.rotation == 90


def test_page_without_text(settings: ScannerSettings) -> None:
    page = inspect_pdf(build_pdf([Page(content="0 0 1 rg 72 72 200 200 re f")]), settings).pages[0]
    for ex in page.extractions:
        assert ex.text.strip() == ""
        assert ex.error is None


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_offset_media_box_with_crop(settings: ScannerSettings, rotation: int) -> None:
    import io

    import pikepdf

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
    a = (page.extraction(PDFIUM).words or [])[0].bbox
    b = (page.extraction(PLUMBER).words or [])[0].bbox
    assert page.extraction(PLUMBER).text == "Hello offset world"
    for p, q in ((a.x0, b.x0), (a.y0, b.y0), (a.x1, b.x1), (a.y1, b.y1)):
        assert abs(p - q) < 3
