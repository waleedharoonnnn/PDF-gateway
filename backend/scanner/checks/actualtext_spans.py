"""Every ActualText value of a page, with where it is drawn (gap 3). Worker side.

ActualText replaces the drawn text for programs that honor it, and extractors differ in
which places they read it from: pdfium uses marked content in the page stream but not
the structure tree, and pypdf reads neither. So the values are read here directly, from:

- ``content``: marked content in the page stream, inline or through a named
  ``/Properties`` entry (pdfium resolves both)
- ``form``: the same inside Form XObjects, at any depth (boxes go through the form
  matrices)
- ``struct``: ``/ActualText`` on structure tree elements, placed through the marked
  content ids (MCIDs) of the element and its descendants

A value whose text cannot be decoded has ``text=None``; one that cannot be placed on
the page has ``box=None``. Both are kept: the comparison treats them as unchecked.
"""

from __future__ import annotations

import ctypes
from typing import Any

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c

from scanner.checks.context import MAX_TEXT_CHARS, _ancestors, _to_page
from scanner.extract.common import PageGeometry
from scanner.geometry import to_display
from scanner.models import ActualTextSpan, BBox

NAME = "actualtext_spans"
MAX_DEPTH = 64  # structure tree nesting
MAX_ELEMENTS = 20_000  # structure elements per page; more is refused, never cut silently


class StructTreeTooLarge(Exception):
    pass


def _decode(buf: bytes) -> str | None:
    try:
        return buf.decode("utf-16-le")[:MAX_TEXT_CHARS]
    except UnicodeDecodeError:
        return None


def _mark_labels(raw: Any) -> list[str | None]:
    """ActualText of every mark around an object, outermost first."""
    out: list[str | None] = []
    for i in range(pdfium_c.FPDFPageObj_CountMarks(raw)):
        mark = pdfium_c.FPDFPageObj_GetMark(raw, i)
        if not mark:
            continue
        size = ctypes.c_ulong()
        if not pdfium_c.FPDFPageObjMark_GetParamStringValue(
            mark, b"ActualText", None, 0, ctypes.byref(size)
        ):
            continue
        if size.value <= 2:
            out.append("")
            continue
        buf = ctypes.create_string_buffer(size.value)
        pdfium_c.FPDFPageObjMark_GetParamStringValue(
            mark,
            b"ActualText",
            ctypes.cast(buf, ctypes.POINTER(ctypes.c_ushort)),
            size.value,
            ctypes.byref(size),
        )
        out.append(_decode(buf.raw[: size.value - 2]))
    return out


def _union(a: BBox | None, b: BBox) -> BBox:
    if a is None:
        return b
    return BBox(x0=min(a.x0, b.x0), y0=min(a.y0, b.y0), x1=max(a.x1, b.x1), y1=max(a.y1, b.y1))


class _Open:
    def __init__(self, text: str | None, source: str, box: BBox) -> None:
        self.text, self.source, self.box, self.objects = text, source, box, 1


def _struct_text(elem: Any) -> str | bool | None:
    """The element's ActualText; False when it has none; None when it cannot be read."""
    n = pdfium_c.FPDF_StructElement_GetActualText(elem, None, 0)
    if n == 0:
        return False
    if n <= 2:
        return ""
    buf = ctypes.create_string_buffer(n)
    pdfium_c.FPDF_StructElement_GetActualText(elem, buf, n)
    return _decode(buf.raw[: n - 2])


def _mcids(elem: Any, depth: int, budget: list[int]) -> set[int]:
    """Marked content ids of an element and all its descendants."""
    if depth > MAX_DEPTH:
        raise StructTreeTooLarge
    out: set[int] = set()
    for i in range(max(0, pdfium_c.FPDF_StructElement_GetMarkedContentIdCount(elem))):
        mcid = pdfium_c.FPDF_StructElement_GetMarkedContentIdAtIndex(elem, i)
        if mcid >= 0:
            out.add(mcid)
    for i in range(max(0, pdfium_c.FPDF_StructElement_CountChildren(elem))):
        child = pdfium_c.FPDF_StructElement_GetChildAtIndex(elem, i)
        if child:
            budget[0] -= 1
            if budget[0] < 0:
                raise StructTreeTooLarge
            out |= _mcids(child, depth + 1, budget)
    return out


def _struct_spans(
    page: pdfium.PdfPage, number: int, boxes: dict[int, BBox]
) -> list[ActualTextSpan]:
    tree = pdfium_c.FPDF_StructTree_GetForPage(page.raw)
    if not tree:
        return []
    out: list[ActualTextSpan] = []
    budget = [MAX_ELEMENTS]

    def walk(elem: Any, depth: int) -> None:
        if depth > MAX_DEPTH:
            raise StructTreeTooLarge
        budget[0] -= 1
        if budget[0] < 0:
            raise StructTreeTooLarge
        text = _struct_text(elem)
        if text is not False:
            box: BBox | None = None
            for mcid in sorted(_mcids(elem, depth, [MAX_ELEMENTS])):
                if mcid in boxes:
                    box = _union(box, boxes[mcid])
            out.append(
                ActualTextSpan(
                    page=number,
                    text=text if isinstance(text, str) else None,
                    box=box,
                    source="struct",
                )
            )
        for i in range(max(0, pdfium_c.FPDF_StructElement_CountChildren(elem))):
            child = pdfium_c.FPDF_StructElement_GetChildAtIndex(elem, i)
            if child:
                walk(child, depth + 1)

    try:
        for i in range(max(0, pdfium_c.FPDF_StructTree_CountChildren(tree))):
            elem = pdfium_c.FPDF_StructTree_GetChildAtIndex(tree, i)
            if elem:
                walk(elem, 0)
    finally:
        pdfium_c.FPDF_StructTree_Close(tree)
    return out


def collect_spans(page: pdfium.PdfPage, number: int, geo: PageGeometry) -> list[ActualTextSpan]:
    """All ActualText values of the page. Raises on anything it cannot read safely."""
    spans: list[ActualTextSpan] = []
    open_: dict[tuple[str | None, str], _Open] = {}
    mcid_boxes: dict[int, BBox] = {}

    def close(keep: set[tuple[str | None, str]]) -> None:
        for key in [k for k in open_ if k not in keep]:
            g = open_.pop(key)
            spans.append(
                ActualTextSpan(
                    page=number, text=g.text, box=g.box, source=g.source, objects=g.objects
                )
            )

    for obj in page.get_objects():
        chain = _ancestors(obj)
        try:
            box: BBox | None = to_display(
                _to_page(obj.get_bounds(), chain), geo.cropbox, geo.rotation
            )
        except pdfium.PdfiumError:
            box = None  # draws nothing; its label still counts, without a place
        raw = obj.raw
        if box is not None and not chain:
            mcid = pdfium_c.FPDFPageObj_GetMarkedContentID(raw)
            if mcid >= 0:
                mcid_boxes[mcid] = _union(mcid_boxes.get(mcid), box)
        if obj.type == pdfium_c.FPDF_PAGEOBJ_FORM:
            continue  # its contents are listed one by one
        source = "form" if chain else "content"
        keys: set[tuple[str | None, str]] = set()
        for text in _mark_labels(raw):
            key = (text, source)
            keys.add(key)
            if key in open_ and box is not None:
                g = open_[key]
                g.box = _union(g.box, box)
                g.objects += 1
            elif key not in open_:
                if box is None:
                    spans.append(ActualTextSpan(page=number, text=text, box=None, source=source))
                    keys.discard(key)
                else:
                    open_[key] = _Open(text, source, box)
        close(keys)
    close(set())
    spans.extend(_struct_spans(page, number, mcid_boxes))
    return spans
