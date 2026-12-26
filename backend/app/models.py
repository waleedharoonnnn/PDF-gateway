"""Database tables: scans (state, progress and the result as JSON), and since batch 7
the accounts that own them, their login sessions, API keys and rate-limit counters.

PDFs and page images are never stored here (docs/project-context.md section 12); they
stay in memory during the scan, and page images go to the file store. Passwords, session
tokens and API keys are stored only as hashes.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    Text,
    func,
)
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


class AccountKind(StrEnum):
    GUEST = "guest"  # "Continue as guest": no email, no password
    USER = "user"  # signed up with email and password


class Account(Base):
    __tablename__ = "accounts"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(8))
    # Lower case. Never logged.
    email: Mapped[str | None] = mapped_column(String(254), unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)  # argon2id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("kind IN ('guest', 'user')", name="accounts_kind_valid"),
        CheckConstraint(
            "kind = 'guest' OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name="accounts_user_has_login",
        ),
    )


class AuthSession(Base):
    """A login: the browser holds the token in an httpOnly cookie, we hold its hash."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)  # sha256 hex
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        Index("sessions_account_idx", "account_id"),
        Index("sessions_expires_idx", "expires_at"),
    )


class ApiKey(Base):
    """A key for other programs (``Authorization: Bearer <key>``). Shown once; we keep its
    hash and a short prefix so the owner can tell keys apart."""

    __tablename__ = "api_keys"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(60))
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)  # sha256 hex
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("api_keys_account_idx", "account_id"),)


class RateCounter(Base):
    """Requests counted per key and time window, shared by every app process (Vercel
    starts many). Keys hold no email or address in clear text."""

    __tablename__ = "rate_counters"

    key: Mapped[str] = mapped_column(String(128))
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    count: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        PrimaryKeyConstraint("key", "window_start", name="rate_counters_pkey"),
        Index("rate_counters_expires_idx", "expires_at"),
    )


class Scan(Base):
    __tablename__ = "scans"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    # Who may see it. Scans from before batch 7 have no owner and are shown to nobody.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE")
    )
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
        Index("scans_owner_created_idx", "owner_id", "created_at"),
    )
