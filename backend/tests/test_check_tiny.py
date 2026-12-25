"""Tiny text check: effective font size after Tf, Tm, cm and Form XObject matrices."""

import pytest

from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import of_type, page_checks
from tests.pdfgen import HELVETICA, Page, build_pdf, form_xobject

TINY = FindingType.TINY_TEXT


def _sizes(content: str, settings: ScannerSettings, resources: str = "", **objects: bytes):
    pdf = build_pdf([Page(content=content, resources=resources)], objects)
    findings, errors = page_checks(pdf, settings)
    assert errors == []
    return [f.evidence["font_size_pt"] for f in of_type(findings, TINY)]


@pytest.mark.parametrize(
    "content",
    [
        "BT /F1 1 Tf 72 700 Td (Small print) Tj ET",
        "BT /F1 12 Tf 0.1 0 0 0.1 72 700 Tm (Small print) Tj ET",
        "q 0.1 0 0 0.1 0 0 cm BT /F1 12 Tf 720 7000 Td (Small print) Tj ET Q",
    ],
)
def test_tiny_text_flagged(content: str, settings: ScannerSettings) -> None:
    sizes = _sizes(content, settings)
    assert len(sizes) == 1
    assert sizes[0] == pytest.approx(1.2, abs=0.25)


def test_horizontal_squeeze_counts(settings: ScannerSettings) -> None:
    assert len(_sizes("BT /F1 14 Tf 1 Tz 72 700 Td (Squeezed words) Tj ET", settings)) == 1


def test_finding_fields(settings: ScannerSettings) -> None:
    pdf = build_pdf([Page(content="BT /F1 2 Tf 72 700 Td (Small print) Tj ET")])
    (f,) = of_type(page_checks(pdf, settings)[0], TINY)
    assert f.severity == Severity.MEDIUM and f.text == "Small print" and f.box is not None
    assert f.evidence["threshold_pt"] == settings.tiny_text_pt


def test_scaled_form_xobject(settings: ScannerSettings) -> None:
    form = form_xobject("BT /F1 12 Tf 0 0 Td (Small print) Tj ET", (0, 0, 300, 50), "/F1 @helv")
    content = "q 0.1 0 0 0.1 72 400 cm /Fx Do Q"
    sizes = _sizes(content, settings, "/XObject << /Fx @fx >>", fx=form, helv=HELVETICA)
    assert sizes == [pytest.approx(1.2, abs=0.05)]


@pytest.mark.parametrize("size", [12, 6, 4.5])
def test_normal_and_footnote_sizes_pass(size: float, settings: ScannerSettings) -> None:
    assert _sizes(f"BT /F1 {size} Tf 72 700 Td (Footnote text) Tj ET", settings) == []


def test_threshold_is_configurable(settings: ScannerSettings) -> None:
    strict = settings.model_copy(update={"tiny_text_pt": 7.0})
    assert _sizes("BT /F1 6 Tf 72 700 Td (Footnote text) Tj ET", strict) == [6.0]
