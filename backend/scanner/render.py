"""Render pages to PNG with pypdfium2 (crop box, page rotation applied, annotations drawn)."""

import io
import math

import pypdfium2 as pdfium
from PIL import Image

from scanner.errors import IntakeError, RejectCode
from scanner.models import RenderedPage


def render_page(
    page: pdfium.PdfPage, number: int, dpi: int, max_pixels: int
) -> tuple[RenderedPage, Image.Image]:
    """Render ``page``. Returns the PNG result and the RGB image, kept for pixel checks."""
    scale = dpi / 72
    width_pt, height_pt = page.get_size()
    if math.ceil(width_pt * scale) * math.ceil(height_pt * scale) > max_pixels:
        raise IntakeError(RejectCode.PAGE_TOO_LARGE, f"Page {number} is too large to render.")
    try:
        bitmap = page.render(scale=scale)
        image = bitmap.to_pil().convert("RGB")
        buf = io.BytesIO()
        image.save(buf, format="PNG")
    except Exception as exc:
        raise IntakeError(
            RejectCode.RENDER_FAILED, f"Page {number} could not be rendered."
        ) from exc
    rendered = RenderedPage(
        page=number, dpi=dpi, width_px=image.width, height_px=image.height, png=buf.getvalue()
    )
    return rendered, image
