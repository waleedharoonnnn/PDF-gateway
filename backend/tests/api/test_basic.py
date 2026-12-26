"""API pieces that need no database: limits, error shape, file names, storage, helpers."""

from __future__ import annotations

import io
import ssl
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr, ValidationError

from app import filestore
from app.config import AppSettings, StorageBackend
from app.db import prepare_url
from app.filestore.local import LocalStore
from app.main import create_app
from app.models import ScanStepName
from app.runner import ProgressWriter, display_png, progress_step
from app.upload import DEFAULT_FILE_NAME, MAX_FILE_NAME, clean_file_name
from scanner.config import ScannerSettings
from scanner.models import Progress, ScanStep


def no_db_settings(**update: Any) -> AppSettings:
    return AppSettings(_env_file=None).model_copy(update={"database_url": None, **update})  # type: ignore[call-arg]


@pytest.fixture
def client() -> Iterator[TestClient]:
    scanner = ScannerSettings(_env_file=None, max_file_mb=1)  # type: ignore[call-arg]
    with TestClient(create_app(no_db_settings(), scanner)) as c:
        yield c


def assert_error(response: Any, status: int, code: str) -> None:
    assert response.status_code == status
    body = response.json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert "Traceback" not in response.text


# --- service routes and the error shape ------------------------------------------------


def test_health_does_not_need_the_database(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["version"]


def test_limits(client: TestClient) -> None:
    assert client.get("/limits").json() == {
        "max_file_mb": 1.0,
        "max_file_bytes": 1024 * 1024,
        "max_pages": 30,
        "file_retention_hours": 24.0,
    }


def test_scan_routes_answer_503_without_a_database(client: TestClient) -> None:
    assert_error(client.get("/scans"), 503, "database_unavailable")
    files = {"file": ("a.pdf", b"%PDF-1.4", "application/pdf")}
    assert_error(client.post("/scans", files=files), 503, "database_unavailable")


def test_unknown_route_and_method_use_the_error_shape(client: TestClient) -> None:
    assert_error(client.get("/nope"), 404, "not_found")
    assert_error(client.put("/health"), 405, "method_not_allowed")


def test_validation_error_names_the_field_not_the_value(client: TestClient) -> None:
    import uuid

    from app.auth import Principal, require_principal

    # Signed in (without a database), so the path is what gets checked.
    client.app.dependency_overrides[require_principal] = lambda: Principal(  # type: ignore[attr-defined]
        uuid.uuid4(), "guest", None, "cookie"
    )
    response = client.get("/scans/not-a-uuid-secret-name.pdf")
    assert_error(response, 422, "invalid_request")
    assert "secret-name" not in response.text
    assert "scan_id" in response.json()["error"]["message"]


def test_unexpected_errors_hide_the_details() -> None:
    app = create_app(no_db_settings(), ScannerSettings(_env_file=None))  # type: ignore[call-arg]

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("secret document text")

    with TestClient(app, raise_server_exceptions=False) as c:
        response = c.get("/boom")
    assert_error(response, 500, "internal_error")
    assert "secret" not in response.text


# --- upload size limit -------------------------------------------------------------------


def test_upload_over_the_limit_by_content_length_is_413(client: TestClient) -> None:
    big = b"%PDF-1.4\n" + b"0" * (1024 * 1024 + 70 * 1024)
    response = client.post("/scans", files={"file": ("big.pdf", big, "application/pdf")})
    assert_error(response, 413, "too_large")


def test_chunked_upload_over_the_limit_is_413(client: TestClient) -> None:
    def chunks() -> Iterator[bytes]:
        for _ in range(40):
            yield b"0" * 64 * 1024  # 2.5 MB, no Content-Length

    response = client.post(
        "/scans", content=chunks(), headers={"content-type": "multipart/form-data; boundary=x"}
    )
    assert_error(response, 413, "too_large")


def test_other_routes_accept_only_small_bodies(client: TestClient) -> None:
    response = client.post("/scans/sample", content=b"0" * 100_000)
    assert_error(response, 413, "too_large")


def test_openapi_has_the_gap_fix_fields(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()["components"]["schemas"]
    page = schema["PageSummary"]["properties"]
    for field in ("cross_check", "note", "unchecked_boxes", "actualtext_unchecked"):
        assert field in page
    safe = schema["SafeTextPage"]["properties"]
    for field in ("uncertain", "hard_to_see", "cross_checked"):
        assert field in safe
    kinds = schema["DifferenceType"]["enum"]
    for kind in ("hard_to_see_text", "ocr_disagreement", "actual_text_mismatch"):
        assert kind in kinds
    detail = schema["ScanDetail"]["properties"]
    for field in ("status", "step", "pages_done", "pages_total", "verdict", "findings", "files"):
        assert field in detail


# --- file names --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("report.pdf", "report.pdf"),
        ("../../etc/passwd.pdf", "passwd.pdf"),
        ("C:\\Users\\me\\Desktop\\scan.pdf", "scan.pdf"),
        ("in\u202evoice\u200b.pdf", "invoice.pdf"),
        ("tab\tand\nnewline.pdf", "tab and newline.pdf"),
        ("", DEFAULT_FILE_NAME),
        (None, DEFAULT_FILE_NAME),
        ("...", DEFAULT_FILE_NAME),
        ("e\u0301.pdf", "\u00e9.pdf"),
    ],
)
def test_clean_file_name(raw: str | None, expected: str) -> None:
    assert clean_file_name(raw) == expected


def test_long_file_name_keeps_its_extension() -> None:
    name = clean_file_name("a" * 500 + ".pdf")
    assert len(name) <= MAX_FILE_NAME and name.endswith("….pdf")


# --- file store --------------------------------------------------------------------------


def test_local_store_round_trip(tmp_path: Path) -> None:
    store = LocalStore(tmp_path / "files")
    prefix = filestore.new_prefix()
    key = filestore.page_key(prefix, 3)
    store.put(key, b"png", "image/png")
    assert store.get(key) == b"png"
    assert not list((tmp_path / "files").rglob("*.tmp"))
    store.delete(filestore.scan_keys(prefix, 3))  # missing files are ignored
    assert store.get(key) is None
    assert not (tmp_path / "files" / prefix).exists()


@pytest.mark.parametrize(
    "key",
    [
        "../x/text.json",
        "0" * 32 + "/../text.json",
        "0" * 32 + "/page-0.png",
        "0" * 32 + "/page-1.png/..",
        "0" * 31 + "/text.json",
        "0" * 32 + "/report.pdf",
        "/" + "0" * 32 + "/text.json",
    ],
)
def test_store_keys_are_checked(tmp_path: Path, key: str) -> None:
    store = LocalStore(tmp_path)
    with pytest.raises(ValueError, match="invalid file key"):
        store.put(key, b"x", "image/png")
    with pytest.raises(ValueError, match="invalid file key"):
        store.get(key)


def test_prefix_is_random_hex() -> None:
    a, b = filestore.new_prefix(), filestore.new_prefix()
    assert a != b and len(a) == 32 and int(a, 16) >= 0


def test_blob_store_uses_a_private_store(monkeypatch: pytest.MonkeyPatch) -> None:
    from vercel.blob import sync as blob

    calls: list[tuple[str, Any, dict[str, Any]]] = []
    monkeypatch.setattr(blob, "put_blob", lambda p, b, **kw: calls.append(("put", p, kw)))
    monkeypatch.setattr(blob, "delete_blob", lambda p, **kw: calls.append(("delete", p, kw)))

    def missing(path: str, **kw: Any) -> Any:
        raise blob.BlobNotFoundError()

    monkeypatch.setattr(blob, "get_blob", missing)
    monkeypatch.delenv("BLOB_READ_WRITE_TOKEN", raising=False)
    settings = no_db_settings(
        storage_backend=StorageBackend.VERCEL_BLOB, blob_token=SecretStr("vercel_blob_rw_x_y")
    )
    store = filestore.make_store(settings)
    prefix = filestore.new_prefix()
    store.put(filestore.text_key(prefix), b"{}", "application/json")
    assert store.get(filestore.page_key(prefix, 1)) is None
    store.delete(filestore.scan_keys(prefix, 1500))
    assert calls[0] == (
        "put",
        f"pdf-gateway/{prefix}/text.json",
        {"access": "private", "content_type": "application/json", "allow_overwrite": True},
    )
    deletes = [c for c in calls if c[0] == "delete"]
    assert [len(d[1]) for d in deletes] == [1000, 501]  # at most 1,000 per request


def test_blob_backend_needs_a_token() -> None:
    settings = no_db_settings(storage_backend=StorageBackend.VERCEL_BLOB, blob_token=None)
    with pytest.raises(ValueError, match="BLOB_READ_WRITE_TOKEN"):
        filestore.make_store(settings)


# --- database URL and settings ------------------------------------------------------------


def test_neon_url_becomes_pg8000_with_verified_tls() -> None:
    url, args = prepare_url(
        "postgresql://u:p@ep-x-pooler.aws.neon.tech/neondb?sslmode=require&channel_binding=require"
    )
    assert url.drivername == "postgresql+pg8000"
    assert dict(url.query) == {}
    context = args["ssl_context"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def test_local_url_can_disable_tls() -> None:
    _, args = prepare_url("postgresql://u:p@localhost/db?sslmode=disable")
    assert "ssl_context" not in args


def test_non_postgres_url_is_refused() -> None:
    with pytest.raises(ValueError, match="PostgreSQL"):
        prepare_url("sqlite:///x.db")


def test_heartbeat_must_be_well_below_the_stale_limit() -> None:
    with pytest.raises(ValidationError):
        AppSettings(_env_file=None, heartbeat_s=200, scan_stale_after_s=300)  # type: ignore[call-arg]


# --- runner helpers ------------------------------------------------------------------------


def test_progress_is_counted_in_pages() -> None:
    assert progress_step(Progress(step=ScanStep.READING, done=3, total=12)) == ("reading", 3, 12)
    # The scanner already counts OCR in pages (both readings of a page done).
    assert progress_step(Progress(step=ScanStep.OCR, done=7, total=12)) == ("ocr", 7, 12)
    assert progress_step(Progress(step=ScanStep.COMPARING, done=12, total=12)) == (
        "comparing",
        12,
        12,
    )
    assert progress_step(Progress(step=ScanStep.DONE, done=12, total=12))[0] == (
        ScanStepName.SAVING
    )


def test_progress_writer_keeps_the_latest_and_beats(monkeypatch: pytest.MonkeyPatch) -> None:
    import uuid

    from app import scans

    written: list[tuple[str, int, int]] = []
    touched: list[uuid.UUID] = []
    monkeypatch.setattr(scans, "set_progress", lambda db, i, *item: written.append(item))
    monkeypatch.setattr(scans, "touch", lambda db, i: touched.append(i))
    writer = ProgressWriter(db=None, scan_id=uuid.uuid4(), heartbeat_s=0.05)  # type: ignore[arg-type]
    for n in range(1, 101):
        writer.update("ocr", n, 100)
    import time

    time.sleep(0.3)
    writer.close()
    assert written[-1] == ("ocr", 100, 100)
    assert len(written) < 100  # coalesced, not one write per call
    assert touched  # heartbeats while nothing changed


def test_display_png_is_shrunk_to_display_width() -> None:
    big = Image.new("RGB", (1654, 2339), "white")
    out = io.BytesIO()
    big.save(out, format="PNG")
    png, width, height = display_png(out.getvalue(), 1200)
    assert (width, height) == (1200, 1697)
    with Image.open(io.BytesIO(png)) as image:
        assert image.format == "PNG" and image.size == (1200, 1697)
