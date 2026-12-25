from __future__ import annotations

from pathlib import Path

import pytest

from scanner.config import ScannerSettings
from scanner.models import CheckError, FindingType, StaticFinding

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
ATTACKS = FIXTURES / "attacks"
GENERATED = FIXTURES / "generated"


@pytest.fixture
def settings() -> ScannerSettings:
    return ScannerSettings(_env_file=None)  # type: ignore[call-arg]


def page_checks(
    pdf: bytes, settings: ScannerSettings, page: int = 1
) -> tuple[list[StaticFinding], list[CheckError]]:
    """Run the static checks on one page in this process (test PDFs only; real files go
    through the sandboxed pipeline)."""
    from scanner.checks import check_page
    from scanner.extract import PageGeometry
    from scanner.intake import open_documents
    from scanner.render import render_page

    docs = open_documents(pdf, settings)
    try:
        p = docs.pdfium[page - 1]
        geo = PageGeometry(
            mediabox=p.get_mediabox(), cropbox=p.get_cropbox(), rotation=p.get_rotation() % 360
        )
        _, image = render_page(p, page, settings.render_dpi, settings.max_page_pixels)
        return check_page(p, page, geo, image, settings.render_dpi, settings, docs.pike)
    finally:
        docs.close()


def of_type(findings: list[StaticFinding], kind: FindingType) -> list[StaticFinding]:
    return [f for f in findings if f.type == kind]


def tesseract_available() -> bool:
    from scanner.ocr import OcrError, find_tesseract

    try:
        find_tesseract(ScannerSettings(_env_file=None))  # type: ignore[call-arg]
    except OcrError:
        return False
    return True


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if tesseract_available():
        return
    skip = pytest.mark.skip(
        reason="Tesseract not found: set GATEWAY_TESSERACT_CMD or add it to PATH"
    )
    for item in items:
        if "tesseract" in item.keywords:
            item.add_marker(skip)
