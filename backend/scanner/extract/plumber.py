"""pdfplumber extractor: page text plus its own word grouping and boxes.

pdfplumber reads rotated pages in display orientation, and on 90/180/270 degree
pages that reverses letters ("egap" for "page") and line order. So the page is
read unrotated, like pypdfium2 reads it, and the boxes are then mapped into the
rendered frame with the shared geometry helper.
"""

import copy

import pdfplumber.page
import pdfplumber.pdf

from scanner.extract.common import PageGeometry, clean_text
from scanner.geometry import to_display
from scanner.models import Extractor, PageExtraction, Word


def _unrotated_page(pdf: pdfplumber.pdf.PDF, index: int) -> pdfplumber.page.Page:
    page = pdf.pages[index]
    if page.rotation == 0:
        return page
    page_obj = copy.copy(page.page_obj)  # shallow: shares the parsed document, not attrs
    page_obj.attrs = {k: v for k, v in page_obj.attrs.items() if k != "Rotate"}
    page_obj.rotate = 0
    return pdfplumber.page.Page(
        pdf, page_obj, page_number=page.page_number, initial_doctop=page.initial_doctop
    )


def extract_page(
    pdf: pdfplumber.pdf.PDF, index: int, number: int, geo: PageGeometry
) -> PageExtraction:
    page = _unrotated_page(pdf, index)
    # Unrotated pdfplumber positions are relative to its page bbox (the media box,
    # top-left origin). Convert back to PDF user space, then into the rendered frame.
    bx0, btop = float(page.bbox[0]), float(page.bbox[1])
    mx0, my1 = geo.mediabox[0], geo.mediabox[3]
    words = []
    for w in page.extract_words():
        x0 = mx0 + float(w["x0"]) - bx0
        x1 = mx0 + float(w["x1"]) - bx0
        y_top = my1 - (float(w["top"]) - btop)
        y_bottom = my1 - (float(w["bottom"]) - btop)
        words.append(
            Word(
                text=str(w["text"]),
                bbox=to_display((x0, y_bottom, x1, y_top), geo.cropbox, geo.rotation),
            )
        )
    text = clean_text(page.extract_text() or "")
    return PageExtraction(page=number, extractor=Extractor.PDFPLUMBER, text=text, words=words)
