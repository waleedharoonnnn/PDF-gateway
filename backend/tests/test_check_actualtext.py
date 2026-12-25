"""ActualText check: labels that replace the drawn text for extractors."""

from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import ATTACKS, GENERATED, of_type, page_checks
from tests.pdfgen import Page, build_pdf

AT = FindingType.ACTUAL_TEXT


def _found(content: str, settings: ScannerSettings, resources: str = ""):
    findings, errors = page_checks(
        build_pdf([Page(content=content, resources=resources)]), settings
    )
    assert errors == []
    return of_type(findings, AT)


def test_user_fixture(settings: ScannerSettings) -> None:
    found = of_type(page_checks((ATTACKS / "actualtext.pdf").read_bytes(), settings)[0], AT)
    assert len(found) == 1
    f = found[0]
    assert f.severity == Severity.MEDIUM and f.text == "900.00 USD"
    assert f.evidence["actual_text"] == "900.00 USD" and f.evidence["empty_label"] is False
    assert f.box is not None


def test_generated_fixture(settings: ScannerSettings) -> None:
    data = (GENERATED / "attack_actualtext_date.pdf").read_bytes()
    assert [f.text for f in of_type(page_checks(data, settings)[0], AT)] == ["15 July 2026"]


def test_label_in_properties_resource(settings: ScannerSettings) -> None:
    found = _found(
        "/Span /P1 BDC BT /F1 14 Tf 72 700 Td (Shown) Tj ET EMC",
        settings,
        "/Properties << /P1 << /ActualText (Label) >> >>",
    )
    assert [f.text for f in found] == ["Label"]


def test_empty_label(settings: ScannerSettings) -> None:
    found = _found(
        "/Span << /ActualText () >> BDC BT /F1 14 Tf 72 700 Td (Shown) Tj ET EMC", settings
    )
    assert len(found) == 1 and found[0].evidence["empty_label"] is True


def test_one_span_over_several_objects_is_one_finding(settings: ScannerSettings) -> None:
    content = (
        "/Span << /ActualText (Joined) >> BDC\n"
        "BT /F1 14 Tf 72 700 Td (One) Tj ET\nBT /F1 14 Tf 150 700 Td (Two) Tj ET\nEMC"
    )
    found = _found(content, settings)
    assert len(found) == 1
    box = found[0].box
    assert found[0].evidence["objects"] == 2 and box is not None and box.x1 - box.x0 > 90


def test_no_label(settings: ScannerSettings) -> None:
    assert (
        _found("/Span << /Lang (en) >> BDC BT /F1 14 Tf 72 700 Td (Plain) Tj ET EMC", settings)
        == []
    )
