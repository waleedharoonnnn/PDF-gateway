"""Typed results. Every per-page result carries its 1-based page number.

Coordinates: PDF points (1/72 inch), origin at the top left of the page as it is
rendered (crop box, after /Rotate), x to the right, y down. Multiply by
``dpi / 72`` to get pixels in the rendered PNG.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Extractor(StrEnum):
    PDFIUM = "pypdfium2"
    PDFPLUMBER = "pdfplumber"
    PYPDF = "pypdf"


class BBox(BaseModel):
    model_config = ConfigDict(frozen=True)

    x0: float
    y0: float
    x1: float
    y1: float


class Word(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    bbox: BBox


class PageInfo(BaseModel):
    page: int = Field(ge=1)
    width_pt: float
    height_pt: float
    rotation: int  # 0, 90, 180 or 270, already applied to width/height and boxes


class PageExtraction(BaseModel):
    page: int = Field(ge=1)
    extractor: Extractor
    text: str
    words: list[Word] | None  # None when the extractor gives no reliable positions
    error: str | None = None  # set when this extractor failed on this page; text is then empty


class RenderedPage(BaseModel):
    page: int = Field(ge=1)
    dpi: int
    width_px: int
    height_px: int
    png: bytes = Field(repr=False, exclude=True)


class PageResult(BaseModel):
    page: int = Field(ge=1)
    info: PageInfo
    extractions: list[PageExtraction]
    render: RenderedPage

    def extraction(self, extractor: Extractor) -> PageExtraction:
        return next(e for e in self.extractions if e.extractor == extractor)


class InspectResult(BaseModel):
    scanner_version: str
    sha256: str
    size_bytes: int
    page_count: int
    pages: list[PageResult]
