"""API response models. The report reuses the scanner's own models, so the OpenAPI
schema (and batch 6's generated types) match what the scanner produces.

Text fields that come from a PDF (file names, findings, safe text, extracted words)
are plain text: the UI must never render them as HTML.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.models import ScanStatus, ScanStepName
from scanner.models import (
    Finding,
    PageExtraction,
    PageSummary,
    Rejection,
    SafeTextPage,
    Verdict,
    VerdictReason,
)


class ErrorBody(BaseModel):
    code: str
    message: str  # fixed text, never document content or a stack trace


class ErrorResponse(BaseModel):
    error: ErrorBody


class FilesState(StrEnum):
    AVAILABLE = "available"  # page images and the file's words can be fetched
    EXPIRED = "expired"  # deleted after the retention period; the report itself remains
    NONE = "none"  # never saved: still checking, blocked before reading, or failed


class ScanFailure(BaseModel):
    code: str
    message: str


class ScanListItem(BaseModel):
    id: uuid.UUID
    file_name: str
    created_at: datetime
    status: ScanStatus
    verdict: Verdict | None  # only set when status is "done"
    differences: int | None
    pages_affected: int | None
    page_count: int | None


class ScanList(BaseModel):
    scans: list[ScanListItem]


class ScanDetail(BaseModel):
    id: uuid.UUID
    file_name: str
    size_bytes: int
    created_at: datetime
    finished_at: datetime | None
    status: ScanStatus
    step: ScanStepName
    # Pages finished in the current step, and the file's page count (0 until known).
    pages_done: int
    pages_total: int
    # Everything below is empty or null until status is "done": a scan that is still
    # checking never has a verdict.
    verdict: Verdict | None
    reasons: list[VerdictReason] = Field(default_factory=list)
    rejected: Rejection | None = None  # why a BLOCKED file was refused
    page_count: int | None
    differences: int | None  # findings after merging; "not cross-checked" is not one
    pages_affected: int | None  # pages with at least one difference
    findings: list[Finding] = Field(default_factory=list)
    pages: list[PageSummary] = Field(default_factory=list)
    safe_text: list[SafeTextPage] = Field(default_factory=list)
    error: ScanFailure | None = None  # set when status is "failed"
    files: FilesState
    files_expire_at: datetime | None


class PageText(BaseModel):
    """What the file says on one page, for the file side of the slider.

    Boxes are PDF points from the top left of the displayed page. Multiply by
    ``image_width_px / width_pt`` to place them on the page image.
    """

    page: int
    width_pt: float
    height_pt: float
    rotation: int
    image_width_px: int
    image_height_px: int
    extractions: list[PageExtraction]  # one per extractor; words is null without positions


class Limits(BaseModel):
    max_file_mb: float
    max_file_bytes: int
    max_pages: int
    # Page images and the file's words are deleted after this long (the PDF is never kept).
    file_retention_hours: float


class Health(BaseModel):
    status: str
    version: str
