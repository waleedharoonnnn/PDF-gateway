"""pypdfium2 extractor: page text plus word boxes built from character boxes."""

import pypdfium2 as pdfium

from scanner.extract.common import PageGeometry, clean_text
from scanner.geometry import Rect, to_display
from scanner.models import Extractor, PageExtraction, Word


def _char_texts(textpage: pdfium.PdfTextPage, count: int) -> list[str]:
    full = textpage.get_text_range()
    if len(full) == count:
        return list(full)
    # Characters outside the BMP make the string longer than the char count.
    return [textpage.get_text_range(i, 1) for i in range(count)]


def extract_page(page: pdfium.PdfPage, number: int, geo: PageGeometry) -> PageExtraction:
    textpage = page.get_textpage()
    try:
        count = textpage.count_chars()
        chars = _char_texts(textpage, count)
        words: list[Word] = []
        current: list[str] = []
        box: list[float] | None = None

        def flush() -> None:
            nonlocal box
            if current and box is not None:
                rect: Rect = (box[0], box[1], box[2], box[3])
                words.append(
                    Word(text="".join(current), bbox=to_display(rect, geo.cropbox, geo.rotation))
                )
            current.clear()
            box = None

        for i, ch in enumerate(chars):
            if not ch or ch.isspace():
                flush()
                continue
            left, bottom, right, top = textpage.get_charbox(i)
            current.append(ch)
            if box is None:
                box = [left, bottom, right, top]
            else:
                box = [
                    min(box[0], left),
                    min(box[1], bottom),
                    max(box[2], right),
                    max(box[3], top),
                ]
        flush()
        text = clean_text(textpage.get_text_range())
    finally:
        textpage.close()
    return PageExtraction(page=number, extractor=Extractor.PDFIUM, text=text, words=words)
