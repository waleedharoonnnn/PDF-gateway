"""pypdf extractor: page text only (pypdf gives no reliable word positions)."""

from pypdf import PageObject

from scanner.extract.common import clean_text
from scanner.models import Extractor, PageExtraction


def extract_page(page: PageObject, number: int) -> PageExtraction:
    text = clean_text(page.extract_text() or "")
    return PageExtraction(page=number, extractor=Extractor.PYPDF, text=text, words=None)
