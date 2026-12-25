import io

import pytest
from PIL import Image

from scanner.config import ScannerSettings
from scanner.errors import IntakeError, RejectCode
from scanner.pipeline import inspect_pdf
from tests.pdfgen import Page, build_pdf, simple_pdf


def test_renders_png_at_configured_dpi(settings: ScannerSettings) -> None:
    for dpi in (72, 200):
        settings.render_dpi = dpi
        render = inspect_pdf(simple_pdf(1), settings).pages[0].render
        image = Image.open(io.BytesIO(render.png))
        assert image.format == "PNG"
        assert render.dpi == dpi
        assert (image.width, image.height) == (render.width_px, render.height_px)
        assert abs(render.width_px - 595 * dpi / 72) <= 1
        assert abs(render.height_px - 842 * dpi / 72) <= 1


def test_png_is_not_in_json(settings: ScannerSettings) -> None:
    assert '"png"' not in inspect_pdf(simple_pdf(1), settings).model_dump_json()


def test_huge_page_is_rejected_before_rendering(settings: ScannerSettings) -> None:
    data = build_pdf([Page.text_lines(["Big page"], size=(14400, 14400))])
    with pytest.raises(IntakeError) as err:
        inspect_pdf(data, settings)
    assert err.value.code == RejectCode.PAGE_TOO_LARGE
