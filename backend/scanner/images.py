"""Images of a page at their stored resolution, for OCR (gap 1 extension). Worker side.

Tiny image text is usually a large, sharp picture scaled down on the page. The picture
stored in the PDF still holds the text at full size, and that stored picture is what a
downstream tool reads when it pulls images out of a PDF. So every image is decoded here
(inside the sandboxed worker: image data is untrusted) and sent on for its own OCR.

- Images nested in Form XObjects are included; their placement goes through the chain
  of form matrices, then the page's crop box and rotation (``to_page``).
- Images under ``image_ocr_min_side_px`` on a side are skipped (icons, bullets).
- Images over ``max_image_ocr_pixels`` are scaled down to it, never skipped.
- Images over ``max_page_pixels`` are not decoded, and any decode error is recorded as a
  check error, so the page needs review. Nothing is skipped silently.
"""

from __future__ import annotations

import io
import math
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image

from scanner.checks.context import Matrix, _ancestors, _apply, _to_page
from scanner.config import ScannerSettings
from scanner.extract.common import PageGeometry
from scanner.geometry import to_display
from scanner.models import Affine, BBox, CheckError, PageImage

NAME = "image_ocr"


class ImageTooLarge(Exception):
    """The stored image has more pixels than may be decoded."""


def _point(x: float, y: float, chain: list[Matrix], geo: PageGeometry) -> tuple[float, float]:
    for m in chain:
        x, y = _apply(m, x, y)
    b = to_display((x, y, x, y), geo.cropbox, geo.rotation)
    return b.x0, b.y0


def placement(
    obj_matrix: Matrix, ancestors: list[Matrix], geo: PageGeometry, width: int, height: int
) -> Affine:
    """Map pixels of a ``width`` x ``height`` picture to display points.

    An image fills the unit square of its matrix, with its first row at the top (t = 1).
    The whole chain is affine for page rotations in steps of 90 degrees, so three points
    give the map.
    """
    chain = [obj_matrix, *ancestors]

    def f(px: float, py: float) -> tuple[float, float]:
        return _point(px / width, 1 - py / height, chain, geo)

    e, f0 = f(0, 0)
    ax, bx = f(1, 0)
    cx, dx = f(0, 1)
    return (ax - e, bx - f0, cx - e, dx - f0, e, f0)


def map_box(m: Affine, x0: float, y0: float, x1: float, y1: float) -> BBox:
    a, b, c, d, e, f = m
    pts = [(a * x + c * y + e, b * x + d * y + f) for x in (x0, x1) for y in (y0, y1)]
    return BBox(
        x0=min(p[0] for p in pts),
        y0=min(p[1] for p in pts),
        x1=max(p[0] for p in pts),
        y1=max(p[1] for p in pts),
    )


def _decode(obj: Any, settings: ScannerSettings) -> tuple[Image.Image, bool]:
    w, h = obj.get_px_size()
    if w * h > settings.max_page_pixels:
        raise ImageTooLarge
    # Decoded with the image's own filters, Decode array and colorspace; the matrix and
    # masks are not applied (placement is mapped separately). pypdfium2 frees the bitmap.
    image = obj.get_bitmap(render=False).to_pil().convert("L")
    if image.width * image.height <= settings.max_image_ocr_pixels:
        return image, False
    k = math.sqrt(settings.max_image_ocr_pixels / (image.width * image.height))
    size = (max(1, int(image.width * k)), max(1, int(image.height * k)))
    return image.resize(size, Image.Resampling.LANCZOS), True


def page_images(
    page: pdfium.PdfPage, number: int, geo: PageGeometry, settings: ScannerSettings
) -> tuple[list[PageImage] | None, list[CheckError]]:
    """Every image of the page worth reading, or None and an error when they are unknown."""
    out: list[PageImage] = []
    errors: list[CheckError] = []
    try:
        objects = list(page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_IMAGE]))
    except Exception as exc:
        return None, [CheckError(page=number, check=NAME, error=type(exc).__name__)]
    for index, obj in enumerate(objects):
        try:
            w, h = obj.get_px_size()
            if min(w, h) < settings.image_ocr_min_side_px:
                continue
            ancestors = _ancestors(obj)
            matrix: Matrix = tuple(obj.get_matrix().get())
            box = to_display(
                _to_page((0, 0, 1, 1), [matrix, *ancestors]), geo.cropbox, geo.rotation
            )
            if box.x1 - box.x0 <= 0 or box.y1 - box.y0 <= 0:
                continue  # drawn with no area: nothing to see, nothing to compare
            image, scaled = _decode(obj, settings)
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            out.append(
                PageImage(
                    page=number,
                    index=index,
                    width_px=image.width,
                    height_px=image.height,
                    scaled=scaled,
                    box=box,
                    to_page=placement(matrix, ancestors, geo, image.width, image.height),
                    png=buf.getvalue(),
                )
            )
        except Exception as exc:  # never skipped silently: the page needs review
            errors.append(CheckError(page=number, check=NAME, error=type(exc).__name__))
    return out, errors
