from dataclasses import dataclass

from scanner.geometry import Rect
from scanner.models import Extractor, PageExtraction


@dataclass(frozen=True)
class PageGeometry:
    """Page boxes in PDF user space, read once from pdfium and shared by all extractors."""

    mediabox: Rect
    cropbox: Rect
    rotation: int


def clean_text(text: str) -> str:
    """Unify line endings only; real normalization happens at comparison time."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def failed(page: int, extractor: Extractor, exc: BaseException) -> PageExtraction:
    # Only the exception type is kept: messages can quote document bytes.
    return PageExtraction(
        page=page, extractor=extractor, text="", words=None, error=type(exc).__name__
    )
