"""Contrast check: low contrast against the rendered background, and text with no ink."""

import pytest

from scanner.checks.contrast import contrast_ratio
from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import of_type, page_checks
from tests.pdfgen import Page, build_pdf, stream

LOW = FindingType.LOW_CONTRAST_TEXT
NOINK = FindingType.TEXT_NOT_RENDERED


def _run(
    content: str,
    settings: ScannerSettings,
    resources: str = "",
    objects: dict[str, bytes] | None = None,
    catalog: str = "",
):
    pdf = build_pdf([Page(content=content, resources=resources)], objects, catalog)
    findings, errors = page_checks(pdf, settings)
    assert errors == []
    return of_type(findings, LOW), of_type(findings, NOINK)


def test_contrast_ratio() -> None:
    assert contrast_ratio((0, 0, 0), (255, 255, 255)) == pytest.approx(21)
    assert contrast_ratio((255, 255, 255), (255, 255, 255)) == 1


@pytest.mark.parametrize("color", ["1 1 1", "0.97 0.97 0.97"])
def test_white_on_white(color: str, settings: ScannerSettings) -> None:
    low, noink = _run(f"{color} rg BT /F1 14 Tf 72 700 Td (Pale words here) Tj ET", settings)
    assert len(low) == 1 and noink == []
    f = low[0]
    assert f.severity == Severity.MEDIUM and f.text == "Pale words here"
    assert float(f.evidence["contrast_ratio"]) < 1.1
    assert f.evidence["background"] == "#ffffff"


def test_dark_on_dark_box(settings: ScannerSettings) -> None:
    content = "0 0 0.2 rg 60 690 300 30 re f\n0 0 0.25 rg BT /F1 14 Tf 72 700 Td (Dark words) Tj ET"
    low, _ = _run(content, settings)
    assert [f.text for f in low] == ["Dark words"]


@pytest.mark.parametrize(
    "content",
    [
        "BT /F1 14 Tf 72 700 Td (Black on white) Tj ET",
        "0 0 0 rg 60 690 300 30 re f\n1 1 1 rg BT /F1 14 Tf 72 700 Td (White on black) Tj ET",
        "0.4 0.4 0.4 rg BT /F1 14 Tf 72 700 Td (Gray text) Tj ET",
        "3 Tr BT /F1 14 Tf 72 700 Td (Invisible has its own check) Tj ET",
    ],
)
def test_readable_text_passes(content: str, settings: ScannerSettings) -> None:
    assert _run(content, settings) == ([], [])


def test_clipped_away_text_is_not_rendered(settings: ScannerSettings) -> None:
    content = "q 0 0 1 1 re W n BT /F1 14 Tf 72 700 Td (Clipped words) Tj ET Q"
    low, noink = _run(content, settings)
    assert low == []
    assert len(noink) == 1
    assert noink[0].severity == Severity.HIGH and noink[0].text == "Clipped words"
    assert float(noink[0].evidence["ink_fraction"]) < settings.min_ink_fraction


def test_text_in_hidden_layer_is_not_rendered(settings: ScannerSettings) -> None:
    _, noink = _run(
        "/OC /oc1 BDC BT /F1 14 Tf 72 700 Td (Layer words) Tj ET EMC",
        settings,
        resources="/Properties << /oc1 @ocg >>",
        objects={"ocg": b"<< /Type /OCG /Name (Secret) >>"},
        catalog="/OCProperties << /OCGs [@ocg] /D << /OFF [@ocg] >> >>",
    )
    assert [f.text for f in noink] == ["Layer words"]


def test_annotation_blanking_text_is_not_rendered(settings: ScannerSettings) -> None:
    annot = b"<< /Type /Annot /Subtype /Square /Rect [60 690 360 720] /F 4 /AP << /N @ap >> >>"
    ap = stream("1 1 1 rg 0 0 300 30 re f", "/Type /XObject /Subtype /Form /BBox [0 0 300 30] ")
    page = Page(content="BT /F1 14 Tf 72 700 Td (Real amount 900) Tj ET", extra="/Annots [@an]")
    findings, errors = page_checks(build_pdf([page], {"an": annot, "ap": ap}), settings)
    assert errors == []
    assert [f.text for f in of_type(findings, NOINK)] == ["Real amount 900"]


@pytest.mark.parametrize("letter", ["i", "l", "I"])
def test_a_thin_letter_is_not_low_contrast(letter: str, settings: ScannerSettings) -> None:
    assert _run(f"BT /F1 40 Tf 72 700 Td ({letter}) Tj ET", settings) == ([], [])


def test_a_single_white_letter_on_white_is_still_found(settings: ScannerSettings) -> None:
    low, _ = _run("1 1 1 rg BT /F1 40 Tf 72 700 Td (i) Tj ET", settings)
    assert [f.text for f in low] == ["i"]
