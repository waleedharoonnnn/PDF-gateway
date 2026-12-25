"""Covered and transparent text: shapes or images drawn on top, or zero opacity."""

import pytest

from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import of_type, page_checks
from tests.pdfgen import Page, build_pdf, gray_image

COVERED = FindingType.COVERED_TEXT
TRANSPARENT = FindingType.TRANSPARENT_TEXT
TEXT = "BT /F1 14 Tf 72 700 Td (Real amount 900) Tj ET\n"
GS = "/ExtGState << /Half << /ca 0.5 >> /Clear << /ca 0 >> >>"


def _run(content: str, settings: ScannerSettings, resources: str = GS, **objects: bytes):
    pdf = build_pdf([Page(content=content, resources=resources)], objects)
    findings, errors = page_checks(pdf, settings)
    assert errors == []
    return findings


def test_white_box_over_text(settings: ScannerSettings) -> None:
    found = of_type(_run(TEXT + "1 1 1 rg 60 690 300 30 re f", settings), COVERED)
    assert len(found) == 1
    f = found[0]
    assert f.severity == Severity.MEDIUM and f.text == "Real amount 900"
    assert f.evidence["covered_by"] == "path" and f.evidence["covered_fraction"] == 1.0


def test_image_over_text(settings: ScannerSettings) -> None:
    # The image could show different words; the render then has ink, but the cover is found.
    content = TEXT + "q 300 0 0 30 60 690 cm /Im1 Do Q"
    findings = _run(content, settings, GS + " /XObject << /Im1 @img >>", img=gray_image(2, 2, 255))
    assert [f.evidence["covered_by"] for f in of_type(findings, COVERED)] == ["image"]


@pytest.mark.parametrize(
    "content",
    [
        "0.9 0.9 1 rg 60 690 300 30 re f\n0 0 0 rg " + TEXT,  # background drawn first
        TEXT + "q /Half gs 1 1 1 rg 60 690 300 30 re f Q",  # half-transparent highlight
        TEXT + "1 0 0 RG 60 690 300 30 re S",  # outline only
        TEXT + "1 1 1 rg 60 690 20 30 re f",  # covers a small part only
    ],
)
def test_not_covered(content: str, settings: ScannerSettings) -> None:
    assert of_type(_run(content, settings), COVERED) == []


def test_transparent_text(settings: ScannerSettings) -> None:
    findings = _run("q /Clear gs " + TEXT + "Q", settings)
    found = of_type(findings, TRANSPARENT)
    assert len(found) == 1 and found[0].evidence["opacity"] == 0.0
    # Reported once, by this check only: not also as low contrast or missing ink.
    assert [f.type for f in findings] == [TRANSPARENT]


def test_half_transparent_text_passes(settings: ScannerSettings) -> None:
    assert of_type(_run("q /Half gs " + TEXT + "Q", settings), TRANSPARENT) == []
