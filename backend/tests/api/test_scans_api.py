"""API tests against Postgres (a throwaway schema; see conftest.py)."""

from __future__ import annotations

import threading
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, text, update
from sqlalchemy.exc import DBAPIError

from app import auth, scans
from app import runner as runner_module
from app.config import AppSettings
from app.db import Database
from app.filestore import page_key
from app.filestore.local import LocalStore
from app.models import Scan
from scanner.models import ScanResult, Verdict
from tests.api.conftest import AppFactory, sign_in, wait_done
from tests.conftest import GENERATED

PNG = b"\x89PNG\r\n\x1a\n"


def _set(db: Database, scan_id: str | uuid.UUID, **values: Any) -> None:
    with db.session() as s:
        s.execute(update(Scan).where(Scan.id == uuid.UUID(str(scan_id))).values(**values))


# --- full scans (need Tesseract) -----------------------------------------------------------


@pytest.mark.tesseract
def test_multi_page_sample_from_upload_to_report(make_client: AppFactory, tmp_path: Path) -> None:
    client = make_client()
    created = client.post("/scans/sample")
    assert created.status_code == 202
    first = created.json()
    assert first["status"] in ("queued", "checking", "done")
    assert first["verdict"] is None or first["status"] == "done"

    body = wait_done(client, first["id"])
    assert body["status"] == "done", body["error"]
    assert body["step"] == "done"
    assert body["verdict"] == "needs_review"
    assert body["page_count"] == 12 and body["pages_done"] == 12 and body["pages_total"] == 12
    assert body["pages_affected"] == 2
    assert body["differences"] == len(body["findings"]) > 0
    assert sorted({p for f in body["findings"] for p in f["pages"]}) == [4, 9]
    assert [p["page"] for p in body["pages"]] == list(range(1, 13))
    assert [p["page"] for p in body["pages"] if p["differences"]] == [4, 9]
    assert all("cross_check" in p and "note" in p for p in body["pages"])
    assert len(body["safe_text"]) == 12 and all("cross_checked" in p for p in body["safe_text"])
    assert body["files"] == "available" and body["files_expire_at"]

    image = client.get(f"/scans/{body['id']}/pages/4")
    assert image.status_code == 200 and image.headers["content-type"] == "image/png"
    assert image.content.startswith(PNG)
    assert image.headers["x-content-type-options"] == "nosniff"

    page = client.get(f"/scans/{body['id']}/pages/4/text").json()
    assert page["page"] == 4 and page["width_pt"] > 0
    assert 0 < page["image_width_px"] <= 1200
    pdfium = next(e for e in page["extractions"] if e["extractor"] == "pypdfium2")
    assert pdfium["words"] and {"text", "bbox"} <= set(pdfium["words"][0])

    missing = client.get(f"/scans/{body['id']}/pages/13")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "page_not_found"

    listed = client.get("/scans").json()["scans"]
    item = next(s for s in listed if s["id"] == body["id"])
    assert item == {
        "id": body["id"],
        "file_name": "sample-12-pages.pdf",
        "created_at": item["created_at"],
        "status": "done",
        "verdict": "needs_review",
        "differences": body["differences"],
        "pages_affected": 2,
        "page_count": 12,
    }


@pytest.mark.tesseract
def test_inline_runner_returns_the_finished_scan(make_client: AppFactory) -> None:
    client = make_client(runner="inline")
    pdf = (GENERATED / "clean_single.pdf").read_bytes()
    response = client.post(
        "/scans", files={"file": ("../folder/In\u202evoice.pdf", pdf, "application/pdf")}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "done"
    assert body["verdict"] == "passed"
    assert body["file_name"] == "Invoice.pdf"
    assert body["differences"] == 0 and body["pages_affected"] == 0
    assert body["files"] == "available"


@pytest.mark.tesseract
def test_saving_page_images_fails_closed(
    make_client: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(self: LocalStore, key: str, data: bytes, content_type: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(LocalStore, "put", broken)
    client = make_client(runner="inline")
    pdf = (GENERATED / "clean_single.pdf").read_bytes()
    body = client.post("/scans", files={"file": ("a.pdf", pdf, "application/pdf")}).json()
    assert body["status"] == "failed"
    assert body["verdict"] is None
    assert body["error"]["code"] == "storage_failed"


def test_not_a_pdf_ends_blocked_with_the_reason(make_client: AppFactory) -> None:
    client = make_client(runner="inline")
    files = {"file": ("notes.pdf", b"just some text", "application/pdf")}
    body = client.post("/scans", files=files).json()
    assert body["status"] == "done"
    assert body["verdict"] == "blocked"
    assert body["rejected"]["code"] == "not_pdf"
    assert body["files"] == "none"
    assert client.get(f"/scans/{body['id']}/pages/1").status_code == 404


# --- runner states ---------------------------------------------------------------------------


def test_restart_fails_scans_that_were_running(make_client: AppFactory, db: Database) -> None:
    owner = auth.create_guest(db)
    queued = scans.create(db, "a.pdf", 10, "0" * 32, queued=True, owner_id=owner)
    checking = scans.create(db, "b.pdf", 10, "1" * 32, queued=False, owner_id=owner)
    client = make_client(account=owner)  # startup of the background runner
    for scan_id in (queued, checking):
        body = client.get(f"/scans/{scan_id}").json()
        assert body["status"] == "failed"
        assert body["verdict"] is None
        assert body["error"]["code"] == "interrupted"


def test_inline_startup_leaves_other_requests_scans_alone(
    make_client: AppFactory, db: Database
) -> None:
    owner = auth.create_guest(db)
    checking = scans.create(db, "b.pdf", 10, "1" * 32, queued=False, owner_id=owner)
    client = make_client(runner="inline", account=owner)
    assert client.get(f"/scans/{checking}").json()["status"] == "checking"


def test_a_scan_that_stopped_saving_progress_is_failed(
    make_client: AppFactory, db: Database
) -> None:
    client = make_client(runner="inline")
    scan_id = scans.create(db, "b.pdf", 10, "1" * 32, queued=False, owner_id=client.account)
    _set(db, scan_id, updated_at=func.now() - timedelta(hours=1))
    body = client.get(f"/scans/{scan_id}").json()
    assert body["status"] == "failed" and body["error"]["code"] == "stalled"
    listed = client.get("/scans").json()["scans"]
    assert next(s for s in listed if s["id"] == str(scan_id))["status"] == "failed"


def test_busy_runner_refuses_more_scans(
    make_client: AppFactory, db: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    started = threading.Event()

    def slow_scan(data: bytes, *args: Any, **kwargs: Any) -> ScanResult:
        started.set()
        release.wait(30)
        raise RuntimeError("stopped by the test")

    monkeypatch.setattr(runner_module, "scan_pdf", slow_scan)
    client = make_client(max_concurrent_scans=1, max_queued_scans=1)
    files = {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}
    first = client.post("/scans", files=files).json()
    assert started.wait(10)
    # One active check per account, so the others come from other guests.
    other = client.app  # same app, other sessions
    second_client = TestClient(other, base_url="https://testserver")
    sign_in(second_client, db, auth.create_guest(db))
    third_client = TestClient(other, base_url="https://testserver")
    sign_in(third_client, db, auth.create_guest(db))
    second = second_client.post("/scans", files=files).json()
    third = third_client.post("/scans", files=files)
    assert third.status_code == 503 and third.json()["error"]["code"] == "busy"
    # While running, the scan has no verdict and cannot be deleted.
    running = client.get(f"/scans/{first['id']}").json()
    assert running["status"] == "checking" and running["verdict"] is None
    assert client.delete(f"/scans/{first['id']}").status_code == 409
    release.set()
    for c, scan in ((client, first), (second_client, second)):
        body = wait_done(c, scan["id"])
        assert body["status"] == "failed" and body["error"]["code"] == "internal_error"


def test_finished_or_failed_scans_cannot_be_reopened(db: Database) -> None:
    scan_id = scans.create(db, "a.pdf", 10, "0" * 32, queued=False)
    assert scans.fail(db, [scan_id], scans.INTERNAL) == 1
    scans.set_progress(db, scan_id, "ocr", 3, 12)
    result = ScanResult(
        scanner_version="t", sha256="0", size_bytes=1, page_count=1,
        verdict=Verdict.PASSED, reasons=[],
    )  # fmt: skip
    assert scans.finish(db, scan_id, result, 1) is False
    with db.session() as s:
        row = s.get(Scan, scan_id)
        assert row is not None
        assert (row.status, row.verdict, row.step) == ("failed", None, "opening")


def test_database_refuses_a_verdict_before_done(db: Database) -> None:
    scan_id = scans.create(db, "a.pdf", 10, "0" * 32, queued=False)
    # pg8000 reports a CHECK violation (SQLSTATE 23514) as ProgrammingError, not
    # IntegrityError, so match the constraint's name instead of the class.
    with pytest.raises(DBAPIError, match="scans_verdict_only_done"):
        _set(db, scan_id, verdict="passed")


# --- delete, expiry, errors -------------------------------------------------------------------


def _done_scan_with_files(
    db: Database, store: LocalStore, owner: uuid.UUID, pages: int = 2
) -> tuple[uuid.UUID, str]:
    prefix = uuid.uuid4().hex
    scan_id = scans.create(db, "a.pdf", 10, prefix, queued=False, owner_id=owner)
    result = ScanResult(
        scanner_version="t", sha256="0", size_bytes=1, page_count=pages,
        verdict=Verdict.PASSED, reasons=[],
    )  # fmt: skip
    for n in range(1, pages + 1):
        store.put(page_key(prefix, n), PNG, "image/png")
    assert scans.finish(db, scan_id, result, pages)
    return scan_id, prefix


def test_delete_removes_the_record_and_files(
    make_client: AppFactory, db: Database, tmp_path: Path
) -> None:
    client = make_client()
    store = LocalStore(tmp_path / "files")
    scan_id, prefix = _done_scan_with_files(db, store, client.account)
    assert client.get(f"/scans/{scan_id}/pages/2").content == PNG
    assert client.delete(f"/scans/{scan_id}").status_code == 204
    assert store.get(page_key(prefix, 1)) is None
    gone = client.get(f"/scans/{scan_id}")
    assert gone.status_code == 404 and gone.json()["error"]["code"] == "scan_not_found"
    assert client.delete(f"/scans/{scan_id}").status_code == 404


def test_files_expire_then_records_are_purged(
    make_client: AppFactory, db: Database, tmp_path: Path
) -> None:
    client = make_client()
    store = LocalStore(tmp_path / "files")
    scan_id, prefix = _done_scan_with_files(db, store, client.account)
    keep_id, keep_prefix = _done_scan_with_files(db, store, client.account)
    _set(db, scan_id, created_at=func.now() - timedelta(hours=25))

    report = scans.cleanup(db, store, 24 * 3600, 30 * 86400)
    assert (report.files_deleted, report.scans_deleted) == (1, 0)
    assert store.get(page_key(prefix, 1)) is None
    assert store.get(page_key(keep_prefix, 1)) == PNG
    body = client.get(f"/scans/{scan_id}").json()
    assert body["files"] == "expired" and body["verdict"] == "passed"
    expired = client.get(f"/scans/{scan_id}/pages/1")
    assert expired.status_code == 410 and expired.json()["error"]["code"] == "files_expired"

    _set(db, scan_id, created_at=func.now() - timedelta(days=31))
    report = scans.cleanup(db, store, 24 * 3600, 30 * 86400)
    assert report.scans_deleted == 1
    assert client.get(f"/scans/{scan_id}").status_code == 404
    assert client.get(f"/scans/{keep_id}").status_code == 200


def test_unknown_scan_is_404(make_client: AppFactory) -> None:
    client = make_client()
    response = client.get(f"/scans/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "scan_not_found", "message": "This check does not exist or was deleted."}
    }


def test_recent_list_is_newest_first_and_limited(make_client: AppFactory, db: Database) -> None:
    client = make_client(runner="inline")
    ids = [
        scans.create(db, f"{n}.pdf", 10, "0" * 32, queued=False, owner_id=client.account)
        for n in range(3)
    ]
    for n, scan_id in enumerate(ids):
        _set(db, scan_id, created_at=func.now() - timedelta(minutes=10 - n))
    listed = client.get("/scans", params={"limit": 2}).json()["scans"]
    assert [s["file_name"] for s in listed] == ["2.pdf", "1.pdf"]
    assert all(s["verdict"] is None for s in listed)
    assert client.get("/scans", params={"limit": 0}).status_code == 422


def test_migrations_ran_in_the_throwaway_schema(db: Database, db_settings: AppSettings) -> None:
    schema = db_settings.db_schema
    assert schema.startswith("test_")
    with db.session() as s:
        tables = s.execute(
            text("SELECT table_name FROM information_schema.tables WHERE table_schema = :s"),
            {"s": schema},
        ).scalars()
        assert set(tables) == {
            "scans",
            "accounts",
            "sessions",
            "api_keys",
            "rate_counters",
            "alembic_version",
        }
        # schema is checked against ^[a-z_][a-z0-9_]*$ by AppSettings
        version = s.execute(text(f'SELECT version_num FROM "{schema}".alembic_version'))  # noqa: S608
        assert version.scalar_one() == "0002"


@pytest.mark.tesseract
def test_ocr_progress_is_counted_in_pages(
    make_client: AppFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[str, int, int]] = []
    real = runner_module.progress_step

    def spy(p: Any) -> tuple[str, int, int]:
        item = real(p)
        seen.append(item)
        return item

    monkeypatch.setattr(runner_module, "progress_step", spy)
    client = make_client(runner="inline")
    assert client.post("/scans/sample").json()["status"] == "done"
    ocr = [item for item in seen if item[0] == "ocr"]
    assert ocr[0] == ("ocr", 0, 12) and ocr[-1] == ("ocr", 12, 12)
