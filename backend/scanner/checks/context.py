"""What every check reads: the page's objects from pdfium, its rendered image, and pikepdf.

Objects are collected once per page in drawing order (``index``), including objects
inside Form XObjects, with their boxes moved into page space. Boxes use the display
frame described in ``scanner.models``.
"""

from __future__ import annotations

import ctypes
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import pikepdf.codec  # registers the "pdfdoc" codec
import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from PIL import Image, ImageChops, ImageStat

from scanner.config import ScannerSettings
from scanner.extract.common import PageGeometry
from scanner.geometry import Rect, to_display
from scanner.models import ActualTextSpan, BBox

if TYPE_CHECKING:
    import pikepdf

RGBA = tuple[int, int, int, int]
# Render modes that draw nothing visible: 3 = invisible, 7 = add to clip path only.
INVISIBLE_MODES = frozenset({3, 7})
# Modes that use the stroke color only (1 = stroke, 5 = stroke and clip).
STROKE_ONLY_MODES = frozenset({1, 5})
MAX_TEXT_CHARS = 2000  # longer object text is cut, so one object cannot flood a report


@dataclass(frozen=True)
class TextRun:
    """One pdfium text object."""

    index: int  # drawing order on the page
    text: str  # what extraction gets (ActualText when present)
    user_box: Rect  # PDF user space of the page
    box: BBox  # display frame
    font_size: float  # effective size in points after all transforms
    render_mode: int
    fill: RGBA
    stroke: RGBA
    actual_text: str | None  # value of an enclosing /ActualText, None if there is none
    in_form: bool

    @property
    def visible_mode(self) -> bool:
        return self.render_mode not in INVISIBLE_MODES

    @property
    def paint(self) -> RGBA:
        """The color the glyphs are painted with."""
        return self.stroke if self.render_mode in STROKE_ONLY_MODES else self.fill


@dataclass(frozen=True)
class Shape:
    """A filled path or an image: something that can cover text drawn before it."""

    index: int
    kind: str  # "path" or "image"
    user_box: Rect
    box: BBox
    opacity: float  # 0-1; images with a soft mask or alpha count as 0 (never opaque)


@dataclass
class PageContext:
    number: int
    settings: ScannerSettings
    geo: PageGeometry
    width_pt: float
    height_pt: float
    image: Image.Image  # RGB render of the crop box, page rotation applied
    dpi: int
    texts: list[TextRun] = field(default_factory=list)
    shapes: list[Shape] = field(default_factory=list)
    pike_pdf: pikepdf.Pdf | None = None
    pike_page: pikepdf.Page | None = None
    # Every ActualText value (gap 3). None when they could not be read.
    actual_texts: list[ActualTextSpan] | None = None

    @property
    def scale(self) -> float:
        return self.dpi / 72

    def pixel_box(self, box: BBox) -> tuple[int, int, int, int] | None:
        """``box`` in render pixels, clamped to the image. None when nothing is left."""
        s = self.scale
        x0 = max(0, math.floor(box.x0 * s))
        y0 = max(0, math.floor(box.y0 * s))
        x1 = min(self.image.width, math.ceil(box.x1 * s))
        y1 = min(self.image.height, math.ceil(box.y1 * s))
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1, y1

    def region(self, box: BBox) -> Image.Image | None:
        px = self.pixel_box(box)
        return None if px is None else self.image.crop(px)


def background(region: Image.Image) -> tuple[int, int, int]:
    """Background color of a text box: the per-channel median (glyphs cover less than half)."""
    med = ImageStat.Stat(region).median
    return int(med[0]), int(med[1]), int(med[2])


def ink_fraction(region: Image.Image, delta: int) -> float:
    """Share of pixels whose color differs from the box background by more than ``delta``."""
    bg = Image.new("RGB", region.size, background(region))
    diff = ImageChops.difference(region, bg).convert("RGB")
    # Largest channel difference per pixel, then count pixels above the threshold.
    r, g, b = diff.split()
    peak = ImageChops.lighter(ImageChops.lighter(r, g), b)
    hist = peak.histogram()
    inked = sum(hist[delta + 1 :])
    return inked / max(1, region.width * region.height)


def area(box: BBox) -> float:
    return max(0.0, box.x1 - box.x0) * max(0.0, box.y1 - box.y0)


def overlap(a: BBox, b: BBox) -> float:
    """Area of the intersection of two boxes."""
    return area(
        BBox(x0=max(a.x0, b.x0), y0=max(a.y0, b.y0), x1=min(a.x1, b.x1), y1=min(a.y1, b.y1))
    )


# --- collecting objects from pdfium -------------------------------------------------

Matrix = tuple[float, float, float, float, float, float]


def _apply(m: Matrix, x: float, y: float) -> tuple[float, float]:
    a, b, c, d, e, f = m
    return a * x + c * y + e, b * x + d * y + f


def _ancestors(obj: Any) -> list[Matrix]:
    """Matrices of the Form XObjects that contain ``obj``, innermost first."""
    out: list[Matrix] = []
    parent = obj.container
    while parent is not None:
        out.append(tuple(parent.get_matrix().get()))
        parent = parent.container
    return out


def _to_page(rect: Rect, chain: list[Matrix]) -> Rect:
    pts = [(rect[0], rect[1]), (rect[2], rect[1]), (rect[0], rect[3]), (rect[2], rect[3])]
    for m in chain:
        pts = [_apply(m, x, y) for x, y in pts]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def _scale(m: Matrix) -> float:
    return math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))


def _color(getter: Any, raw: Any) -> RGBA:
    c = [ctypes.c_uint() for _ in range(4)]
    if not getter(raw, *[ctypes.byref(v) for v in c]):
        return (0, 0, 0, 255)
    return (c[0].value, c[1].value, c[2].value, c[3].value)


def _object_text(raw: Any, textpage: pdfium.PdfTextPage) -> str:
    n = pdfium_c.FPDFTextObj_GetText(raw, textpage.raw, None, 0)
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    pdfium_c.FPDFTextObj_GetText(
        raw, textpage.raw, ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort)), n
    )
    text = buf.raw[: n - 2].decode("utf-16-le", errors="replace")
    return text[:MAX_TEXT_CHARS]


def decode_pdf_string(data: bytes) -> str | None:
    """A PDF text string: UTF-16 or UTF-8 with a byte order mark, else PDFDocEncoding.
    None when it cannot be decoded."""
    try:
        if data.startswith((b"\xfe\xff", b"\xff\xfe")):
            return data.decode("utf-16")
        if data.startswith(b"\xef\xbb\xbf"):
            return data[3:].decode("utf-8")
        return data.decode("pdfdoc")
    except UnicodeError:
        return None


def mark_actual_text(mark: Any) -> tuple[bool, str | None]:
    """(has a label, its value) for one marked-content mark.

    The raw bytes are decoded here: PDFium's string getter misreads UTF-16 labels.
    """
    size = ctypes.c_ulong()
    if not pdfium_c.FPDFPageObjMark_GetParamBlobValue(
        mark, b"ActualText", None, 0, ctypes.byref(size)
    ):
        return False, None
    if size.value == 0:
        return True, ""
    buf = (ctypes.c_ubyte * size.value)()
    if not pdfium_c.FPDFPageObjMark_GetParamBlobValue(
        mark, b"ActualText", buf, size.value, ctypes.byref(size)
    ):
        return True, None
    value = decode_pdf_string(bytes(buf))
    return True, None if value is None else value[:MAX_TEXT_CHARS]


def _actual_text(raw: Any) -> str | None:
    """The /ActualText of any marked-content span around the object."""
    for i in range(pdfium_c.FPDFPageObj_CountMarks(raw)):
        mark = pdfium_c.FPDFPageObj_GetMark(raw, i)
        if not mark:
            continue
        found, value = mark_actual_text(mark)
        if found:
            return value
    return None


def collect_objects(
    page: pdfium.PdfPage, textpage: pdfium.PdfTextPage, geo: PageGeometry
) -> tuple[list[TextRun], list[Shape]]:
    texts: list[TextRun] = []
    shapes: list[Shape] = []
    for index, obj in enumerate(page.get_objects(textpage=textpage)):
        kind = obj.type
        if kind not in (
            pdfium_c.FPDF_PAGEOBJ_TEXT,
            pdfium_c.FPDF_PAGEOBJ_PATH,
            pdfium_c.FPDF_PAGEOBJ_IMAGE,
        ):
            continue
        chain = _ancestors(obj)
        try:
            user_box = _to_page(obj.get_bounds(), chain)
        except pdfium.PdfiumError:
            continue  # an object without bounds draws nothing
        box = to_display(user_box, geo.cropbox, geo.rotation)
        raw = obj.raw
        if kind == pdfium_c.FPDF_PAGEOBJ_TEXT:
            size = ctypes.c_float()
            pdfium_c.FPDFTextObj_GetFontSize(raw, ctypes.byref(size))
            scale = _scale(tuple(obj.get_matrix().get()))
            for m in chain:
                scale *= _scale(m)
            texts.append(
                TextRun(
                    index=index,
                    text=_object_text(raw, textpage),
                    user_box=user_box,
                    box=box,
                    font_size=size.value * scale,
                    render_mode=pdfium_c.FPDFTextObj_GetTextRenderMode(raw),
                    fill=_color(pdfium_c.FPDFPageObj_GetFillColor, raw),
                    stroke=_color(pdfium_c.FPDFPageObj_GetStrokeColor, raw),
                    actual_text=_actual_text(raw),
                    in_form=bool(chain),
                )
            )
        elif kind == pdfium_c.FPDF_PAGEOBJ_PATH:
            fill_mode, stroke = ctypes.c_int(), ctypes.c_int()
            if not pdfium_c.FPDFPath_GetDrawMode(
                raw, ctypes.byref(fill_mode), ctypes.byref(stroke)
            ):
                continue
            if fill_mode.value == pdfium_c.FPDF_FILLMODE_NONE:
                continue  # an outline does not cover what is inside it
            alpha = _color(pdfium_c.FPDFPageObj_GetFillColor, raw)[3]
            shapes.append(Shape(index, "path", user_box, box, alpha / 255))
        else:
            opaque = not pdfium_c.FPDFPageObj_HasTransparency(raw)
            shapes.append(Shape(index, "image", user_box, box, 1.0 if opaque else 0.0))
    return texts, shapes


def build_context(
    page: pdfium.PdfPage,
    number: int,
    geo: PageGeometry,
    image: Image.Image,
    dpi: int,
    settings: ScannerSettings,
    pike_pdf: pikepdf.Pdf | None,
) -> PageContext:
    width, height = page.get_size()
    textpage = page.get_textpage()
    try:
        texts, shapes = collect_objects(page, textpage, geo)
    finally:
        textpage.close()
    pike_page = None
    if pike_pdf is not None:
        pike_page = pike_pdf.pages[number - 1]
    return PageContext(
        number=number,
        settings=settings,
        geo=geo,
        width_pt=width,
        height_pt=height,
        image=image,
        dpi=dpi,
        texts=texts,
        shapes=shapes,
        pike_pdf=pike_pdf,
        pike_page=pike_page,
    )
