"""Database tables. One table: a scan's state, progress and its result as JSON.

PDFs and page images are never stored here (docs/project-context.md section 12); they
stay in memory during the scan, and page images go to the file store.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class ScanStatus(StrEnum):
    QUEUED = "queued"
    CHECKING = "checking"  # never shown as passed: there is no verdict until "done"
    DONE = "done"
    FAILED = "failed"  # the check stopped before it finished; never shown as passed


ACTIVE = (ScanStatus.QUEUED.value, ScanStatus.CHECKING.value)


class ScanStepName(StrEnum):
    QUEUED = "queued"
    OPENING = "opening"  # intake checks; "Opening it safely"
    READING = "reading"  # sandboxed extraction and rendering; "Reading the file's text"
    OCR = "ocr"  # "Reading all pages by eye"
    COMPARING = "comparing"  # "Comparing the two"
    SAVING = "saving"  # page images and the result
    DONE = "done"


class Scan(Base):
    __tablename__ = "scans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Shown in the recent list and the report. Never logged.
    file_name: Mapped[str] = mapped_column(String(255))
    size_bytes: Mapped[int] = mapped_column(Integer)

    status: Mapped[str] = mapped_column(String(16))
    step: Mapped[str] = mapped_column(String(16))
    pages_done: Mapped[int] = mapped_column(Integer, default=0)
    pages_total: Mapped[int] = mapped_column(Integer, default=0)

    # Set together when the scan is done.
    verdict: Mapped[str | None] = mapped_column(String(16))
    page_count: Mapped[int | None] = mapped_column(Integer)
    differences: Mapped[int | None] = mapped_column(Integer)
    pages_affected: Mapped[int | None] = mapped_column(Integer)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    # Set when the scan failed. Fixed text, never document content.
    error_code: Mapped[str | None] = mapped_column(String(32))
    error_message: Mapped[str | None] = mapped_column(Text)

    # Random folder name for this scan's files, and how many page images were saved.
    files_prefix: Mapped[str] = mapped_column(String(64))
    page_images: Mapped[int] = mapped_column(Integer, default=0)
    files_deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'checking', 'done', 'failed')", name="scans_status_valid"
        ),
        # A verdict exists only for a finished scan, so "checking" can never look passed.
        CheckConstraint("verdict IS NULL OR status = 'done'", name="scans_verdict_only_done"),
        Index("scans_created_at_idx", "created_at"),
        Index("scans_status_idx", "status"),
    )
