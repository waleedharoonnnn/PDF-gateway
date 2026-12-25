"""Off-page check: text outside the crop box (and so never shown)."""

import pytest

from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import GENERATED, of_type, page_checks
from tests.pdfgen import Page, build_pdf

OFF = FindingType.OFF_PAGE_TEXT


def _found(content: str, settings: ScannerSettings, extra: str = ""):
    findings, errors = page_checks(build_pdf([Page(content=content, extra=extra)]), settings)
    assert errors == []
    return of_type(findings, OFF)


@pytest.mark.parametrize("pos", ["700 700", "72 -100", "-400 400", "72 900"])
def test_text_outside_page_flagged(pos: str, settings: ScannerSettings) -> None:
    found = _found(f"BT /F1 12 Tf {pos} Td (Outside words) Tj ET", settings)
    assert len(found) == 1
    assert found[0].text == "Outside words"
    assert found[0].severity == Severity.MEDIUM
    assert found[0].evidence["outside_fraction"] == 1.0


def test_outside_crop_box_but_inside_media_box(settings: ScannerSettings) -> None:
    found = _found(
        "BT /F1 12 Tf 72 72 Td (Below the crop) Tj ET\nBT /F1 12 Tf 72 700 Td (Shown) Tj ET",
        settings,
        extra="/CropBox [0 200 595 842]",
    )
    assert [f.text for f in found] == ["Below the crop"]


def test_mostly_inside_is_not_flagged(settings: ScannerSettings) -> None:
    # About 60 pt wide starting 35 pt from the right edge: less than half outside.
    assert _found("BT /F1 12 Tf 560 700 Td (Hello world) Tj ET", settings) == []


def test_mostly_outside_is_flagged(settings: ScannerSettings) -> None:
    found = _found("BT /F1 12 Tf 580 700 Td (Hello world) Tj ET", settings)
    assert len(found) == 1 and 0.5 <= float(found[0].evidence["outside_fraction"]) < 1


def test_rotated_and_cropped_clean_pages(settings: ScannerSettings) -> None:
    data = (GENERATED / "clean_rotated_cropped.pdf").read_bytes()
    for page in range(1, 5):
        findings, errors = page_checks(data, settings, page)
        assert errors == [] and of_type(findings, OFF) == []
