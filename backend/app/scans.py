"""Database operations on scans. Times come from the database clock (``now()``).

Every write that moves a scan forward is guarded by its status, so a scan that already
finished or failed can never be turned back into "checking", and a verdict is only ever
written together with status "done".

Reads take the owner (batch 7): a scan of another account is not found, exactly like a
missing one.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update

from app.db import Database
from app.filestore import FileStore, scan_keys
from app.models import ACTIVE, Scan, ScanStatus, ScanStepName
from scanner.models import ScanResult


@dataclass(frozen=True)
class Failure:
    code: str
    message: str


# Fixed messages. The UI headline for all of them is "The check stopped before it finished".
INTERRUPTED = Failure("interrupted", "The check stopped because the service restarted.")
STALLED = Failure("stalled", "The check stopped responding.")
INTERNAL = Failure("internal_error", "The check stopped because of an error on our side.")
STORAGE = Failure("storage_failed", "The page images could not be saved.")
SHUTDOWN = Failure("interrupted", "The check was cancelled because the service stopped.")


# A PDF's text can hold characters Postgres refuses in JSONB (NUL) or that cannot be
# encoded as UTF-8 (lone surrogates). They become U+FFFD, so a result is never lost.
_UNSTORABLE = re.compile("[\\x00\\ud800-\\udfff]")


def storable(value: Any) -> Any:
    """``value`` (JSON-like) with unstorable characters replaced."""
    if isinstance(value, str):
        return _UNSTORABLE.sub("\ufffd", value)
    if isinstance(value, list):
        return [storable(v) for v in value]
    if isinstance(value, dict):
        return {storable(k): storable(v) for k, v in value.items()}
    return value


def create(
    db: Database,
    file_name: str,
    size_bytes: int,
    prefix: str,
    *,
    queued: bool,
    owner_id: uuid.UUID | None = None,
) -> uuid.UUID:
    scan = Scan(
        owner_id=owner_id,
        file_name=file_name,
        size_bytes=size_bytes,
        status=ScanStatus.QUEUED if queued else ScanStatus.CHECKING,
        step=ScanStepName.QUEUED if queued else ScanStepName.OPENING,
        pages_done=0,
        pages_total=0,
        files_prefix=prefix,
        page_images=0,
    )
    with db.session() as s:
        s.add(scan)
        s.flush()
        return scan.id


def set_progress(db: Database, scan_id: uuid.UUID, step: str, done: int, total: int) -> None:
    with db.session() as s:
        s.execute(
            update(Scan)
            .where(Scan.id == scan_id, Scan.status.in_(ACTIVE))
            .values(
                status=ScanStatus.CHECKING,
                step=step,
                pages_done=done,
                pages_total=total,
                updated_at=func.now(),
            )
        )


def touch(db: Database, scan_id: uuid.UUID) -> None:
    with db.session() as s:
        s.execute(
            update(Scan)
            .where(Scan.id == scan_id, Scan.status.in_(ACTIVE))
            .values(updated_at=func.now())
        )


def finish(db: Database, scan_id: uuid.UUID, result: ScanResult, page_images: int) -> bool:
    """Save the result. False when the scan was no longer running (nothing is written)."""
    affected = sum(1 for p in result.pages if p.differences > 0)
    with db.session() as s:
        done = s.execute(
            update(Scan)
            .where(Scan.id == scan_id, Scan.status.in_(ACTIVE))
            .values(
                status=ScanStatus.DONE,
                step=ScanStepName.DONE,
                pages_done=result.page_count,
                pages_total=result.page_count,
                verdict=result.verdict.value,
                page_count=result.page_count,
                differences=len(result.findings),
                pages_affected=affected,
                result=storable(result.model_dump(mode="json")),
                page_images=page_images,
                updated_at=func.now(),
                finished_at=func.now(),
            )
            .returning(Scan.id)
        ).all()
    return bool(done)


def fail(db: Database, scan_ids: list[uuid.UUID], failure: Failure) -> int:
    if not scan_ids:
        return 0
    with db.session() as s:
        done = s.execute(
            update(Scan)
            .where(Scan.id.in_(scan_ids), Scan.status.in_(ACTIVE))
            .values(
                status=ScanStatus.FAILED,
                error_code=failure.code,
                error_message=failure.message,
                updated_at=func.now(),
                finished_at=func.now(),
            )
            .returning(Scan.id)
        ).all()
    return len(done)


def fail_all_active(db: Database, failure: Failure) -> int:
    """At startup of the background runner (one process): nothing can still be running."""
    with db.session() as s:
        done = s.execute(
            update(Scan)
            .where(Scan.status.in_(ACTIVE))
            .values(
                status=ScanStatus.FAILED,
                error_code=failure.code,
                error_message=failure.message,
                updated_at=func.now(),
                finished_at=func.now(),
            )
            .returning(Scan.id)
        ).all()
    return len(done)


def is_stale(scan: Scan, stale_after_s: float) -> bool:
    """A checking scan that saved nothing for too long has stopped. Queued scans wait
    behind others without saving, so only a restart (startup) fails them."""
    if scan.status != ScanStatus.CHECKING:
        return False
    return scan.updated_at < datetime.now(UTC) - timedelta(seconds=stale_after_s)


def _load(db: Database, scan_id: uuid.UUID, owner_id: uuid.UUID | None) -> Scan | None:
    with db.session() as s:
        scan = s.get(Scan, scan_id)
    if scan is None or (owner_id is not None and scan.owner_id != owner_id):
        return None
    return scan


def get(
    db: Database, scan_id: uuid.UUID, stale_after_s: float, owner_id: uuid.UUID | None = None
) -> Scan | None:
    """``owner_id`` None: any owner (the runner and tests only; routes always pass one)."""
    scan = _load(db, scan_id, owner_id)
    if scan is not None and is_stale(scan, stale_after_s):
        fail(db, [scan.id], STALLED)
        scan = _load(db, scan_id, owner_id)
    return scan


def active_count(db: Database, owner_id: uuid.UUID) -> int:
    with db.session() as s:
        return int(
            s.scalar(
                select(func.count())
                .select_from(Scan)
                .where(Scan.owner_id == owner_id, Scan.status.in_(ACTIVE))
            )
            or 0
        )


def recent(
    db: Database, limit: int, stale_after_s: float, owner_id: uuid.UUID | None = None
) -> list[Scan]:
    query = select(Scan).order_by(Scan.created_at.desc(), Scan.id).limit(limit)
    if owner_id is not None:
        query = query.where(Scan.owner_id == owner_id)
    with db.session() as s:
        rows = list(s.scalars(query))
    stale = [r.id for r in rows if is_stale(r, stale_after_s)]
    if stale:
        fail(db, stale, STALLED)
        with db.session() as s:
            rows = list(s.scalars(query))
    return rows


def remove(db: Database, scan_id: uuid.UUID) -> None:
    with db.session() as s:
        s.execute(delete(Scan).where(Scan.id == scan_id))


def keys_of(scan: Scan) -> list[str]:
    return scan_keys(scan.files_prefix, scan.page_images)


@dataclass
class CleanupReport:
    files_deleted: int = 0
    scans_deleted: int = 0


def cleanup(
    db: Database,
    store: FileStore,
    file_retention_s: float,
    scan_retention_s: float,
    batch: int = 100,
) -> CleanupReport:
    """Delete expired files, then old scan records (and any files they still have).

    Runs at startup and after each scan, never on a timer, so the database can sleep.
    """
    report = CleanupReport()
    file_cutoff = func.now() - timedelta(seconds=file_retention_s)
    with db.session() as s:
        expired = list(
            s.scalars(
                select(Scan)
                .where(
                    Scan.files_deleted_at.is_(None),
                    Scan.page_images > 0,
                    Scan.status.not_in(ACTIVE),
                    Scan.created_at < file_cutoff,
                )
                .limit(batch)
            )
        )
    for scan in expired:
        store.delete(keys_of(scan))
        with db.session() as s:
            s.execute(update(Scan).where(Scan.id == scan.id).values(files_deleted_at=func.now()))
        report.files_deleted += 1

    record_cutoff = func.now() - timedelta(seconds=scan_retention_s)
    with db.session() as s:
        old = list(s.scalars(select(Scan).where(Scan.created_at < record_cutoff).limit(batch)))
    for scan in old:
        if scan.page_images > 0 and scan.files_deleted_at is None:
            store.delete(keys_of(scan))
        remove(db, scan.id)
        report.scans_deleted += 1
    return report
