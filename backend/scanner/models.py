"""Typed results. Every per-page result carries its 1-based page number.

Coordinates: PDF points (1/72 inch), origin at the top left of the page as it is
rendered (crop box, after /Rotate), x to the right, y down. Multiply by
``dpi / 72`` to get pixels in the rendered PNG.
"""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Extractor(StrEnum):
    PDFIUM = "pypdfium2"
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


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FindingType(StrEnum):
    INVISIBLE_TEXT = "invisible_text"
    TINY_TEXT = "tiny_text"
    OFF_PAGE_TEXT = "off_page_text"
    LOW_CONTRAST_TEXT = "low_contrast_text"
    TEXT_NOT_RENDERED = "text_not_rendered"
    TRANSPARENT_TEXT = "transparent_text"
    COVERED_TEXT = "covered_text"
    HIDDEN_LAYER = "hidden_layer"
    ACTUAL_TEXT = "actual_text"
    FONT_MAP_MISMATCH = "font_map_mismatch"
    FONT_MAP_SUSPICIOUS = "font_map_suspicious"
    FONT_MAP_MISSING = "font_map_missing"
    FONT_UNCHECKED = "font_unchecked"


Evidence = dict[str, str | int | float | bool]


class StaticFinding(BaseModel):
    """A signal from a static check. The comparison step (batch 3) decides the verdict.

    ``text`` is the file's text involved (empty when none). It is document content:
    it may be shown in the report but must never be logged.
    """

    model_config = ConfigDict(frozen=True)

    type: FindingType
    check: str
    page: int = Field(ge=1)
    severity: Severity
    box: BBox | None  # None for page- or font-level findings
    text: str = ""
    evidence: Evidence = Field(default_factory=dict)


class CheckError(BaseModel):
    """A check that could not run on a page. Never treated as a pass."""

    model_config = ConfigDict(frozen=True)

    page: int = Field(ge=1)
    check: str
    error: str  # exception type name only: messages can quote document bytes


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
    static_findings: list[StaticFinding] = Field(default_factory=list)
    check_errors: list[CheckError] = Field(default_factory=list)

    def extraction(self, extractor: Extractor) -> PageExtraction:
        return next(e for e in self.extractions if e.extractor == extractor)


class InspectResult(BaseModel):
    scanner_version: str
    sha256: str
    size_bytes: int
    page_count: int
    pages: list[PageResult]


# --- Batch 3: OCR, comparison, verdict -----------------------------------------------


class OcrWord(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str
    bbox: BBox  # points, display frame (same as extractor word boxes)
    conf: float  # 0-100, from Tesseract
    line: int  # line number on the page, in Tesseract's reading order


class PageOcr(BaseModel):
    page: int = Field(ge=1)
    words: list[OcrWord]
    engine: str  # Tesseract version and settings, part of the cache key

    @property
    def mean_conf(self) -> float | None:
        if not self.words:
            return None
        return sum(w.conf for w in self.words) / len(self.words)


class Verdict(StrEnum):
    PASSED = "passed"
    NEEDS_REVIEW = "needs_review"
    BLOCKED = "blocked"


class VerdictReason(StrEnum):
    DIFFERENCES = "differences"
    LOW_OCR_CONFIDENCE = "low_ocr_confidence"
    CHECK_ERROR = "check_error"
    EXTRACTOR_ERROR = "extractor_error"
    COMPARE_LIMIT = "compare_limit"
    REJECTED = "rejected"


class DifferenceType(StrEnum):
    EXTRA_TEXT = "extra_text"  # in the file, not on the page
    MISSING_TEXT = "missing_text"  # on the page, not in the file
    CHANGED_TEXT = "changed_text"
    CHANGED_ORDER = "changed_order"  # same characters or words, different order


class PageBox(BaseModel):
    model_config = ConfigDict(frozen=True)

    page: int = Field(ge=1)
    box: BBox | None


class Finding(BaseModel):
    """One difference between the page and the file, merged across extractors and pages.

    ``page_text``, ``file_text``, ``title`` and ``explanation`` quote document content:
    they belong in the report and must never be logged.
    """

    id: str
    type: DifferenceType
    severity: Severity
    pages: list[int]
    boxes: list[PageBox]
    page_text: str
    file_text: str
    extractors: list[Extractor]
    title: str
    explanation: str
    signals: list[FindingType] = Field(default_factory=list)  # overlapping static signals


class PageSummary(BaseModel):
    page: int = Field(ge=1)
    differences: int
    ocr_mean_conf: float | None
    low_confidence: bool
    compare_limit: bool = False
    extractor_errors: list[Extractor] = Field(default_factory=list)
    static_findings: list[StaticFinding] = Field(default_factory=list)
    check_errors: list[CheckError] = Field(default_factory=list)


class SafeTextPage(BaseModel):
    page: int = Field(ge=1)
    text: str  # from OCR of the rendered page only, never from the PDF text layer


class Rejection(BaseModel):
    code: str
    message: str  # fixed text, never document content


class ScanStep(StrEnum):
    READING = "reading"
    OCR = "ocr"
    COMPARING = "comparing"
    DONE = "done"


class Progress(BaseModel):
    step: ScanStep
    done: int
    total: int


class ScanResult(BaseModel):
    scanner_version: str
    sha256: str
    size_bytes: int
    page_count: int
    verdict: Verdict
    reasons: list[VerdictReason]
    rejected: Rejection | None = None
    findings: list[Finding] = Field(default_factory=list)
    pages: list[PageSummary] = Field(default_factory=list)
    safe_text: list[SafeTextPage] = Field(default_factory=list)
    seconds: float = 0.0
