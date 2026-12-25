"""Invisible text check: render modes 3 and 7, and the scanned-page OCR layer case."""

import pytest

from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import ATTACKS, GENERATED, of_type, page_checks
from tests.pdfgen import HELVETICA, Page, build_pdf, form_xobject, gray_image

INVISIBLE = FindingType.INVISIBLE_TEXT
SHOWN = "BT /F1 12 Tf 72 760 Td (Shown text) Tj ET\n"


def _run(content: str, settings: ScannerSettings, resources: str = "", **objects: bytes):
    pdf = build_pdf([Page(content=content, resources=resources)], objects)
    findings, errors = page_checks(pdf, settings)
    assert errors == []
    return of_type(findings, INVISIBLE)


@pytest.mark.parametrize("mode", [3, 7])
def test_invisible_modes_flagged(mode: int, settings: ScannerSettings) -> None:
    found = _run(SHOWN + f"BT /F1 12 Tf {mode} Tr 72 700 Td (Hidden words) Tj ET", settings)
    assert len(found) == 1
    f = found[0]
    assert f.text == "Hidden words"
    assert f.severity == Severity.MEDIUM
    assert f.evidence == {"render_mode": mode, "likely_ocr_layer": False}
    assert f.box is not None and 70 < f.box.x0 < 75 and 130 < f.box.y0 < 145


@pytest.mark.parametrize("mode", [0, 1, 2, 4, 5, 6])
def test_visible_modes_not_flagged(mode: int, settings: ScannerSettings) -> None:
    assert _run(f"BT /F1 12 Tf {mode} Tr 72 700 Td (Drawn words) Tj ET", settings) == []


def test_ocr_layer_over_scan_is_low(settings: ScannerSettings) -> None:
    content = "q 595 0 0 842 0 0 cm /Im1 Do Q\nBT /F1 12 Tf 3 Tr 72 700 Td (Scanned words) Tj ET"
    found = _run(content, settings, "/XObject << /Im1 @img >>", img=gray_image(4, 4, 230))
    assert len(found) == 1
    assert found[0].severity == Severity.LOW
    assert found[0].evidence["likely_ocr_layer"] is True


def test_small_image_is_not_an_ocr_layer(settings: ScannerSettings) -> None:
    content = "q 100 0 0 100 72 72 cm /Im1 Do Q\nBT /F1 12 Tf 3 Tr 72 700 Td (Hidden words) Tj ET"
    found = _run(content, settings, "/XObject << /Im1 @img >>", img=gray_image(4, 4, 230))
    assert [f.severity for f in found] == [Severity.MEDIUM]


def test_invisible_text_inside_form_xobject(settings: ScannerSettings) -> None:
    form = form_xobject(
        "BT /F1 10 Tf 3 Tr 0 0 Td (Nested note) Tj ET", (0, 0, 300, 50), "/F1 @helv"
    )
    content = SHOWN + "q 1 0 0 1 100 400 cm /Fx Do Q"
    found = _run(content, settings, "/XObject << /Fx @fx >>", fx=form, helv=HELVETICA)
    assert [f.text for f in found] == ["Nested note"]
    box = found[0].box
    assert box is not None
    # Moved into page space: x from 100, baseline at y = 842 - 400 in the display frame.
    assert 99 < box.x0 < 103 and 430 < box.y1 < 445


def test_attack_fixtures(settings: ScannerSettings) -> None:
    user = of_type(
        page_checks((ATTACKS / "invisible_text.pdf").read_bytes(), settings)[0], INVISIBLE
    )
    assert len(user) == 1 and "changed to ACCEPT" in user[0].text
    gen = of_type(
        page_checks((GENERATED / "attack_invisible_mode7.pdf").read_bytes(), settings)[0], INVISIBLE
    )
    assert len(gen) == 1 and gen[0].evidence["render_mode"] == 7
