import io
from pathlib import Path

import pikepdf
import pytest

from scanner.config import ScannerSettings
from scanner.errors import IntakeError, RejectCode
from scanner.pipeline import inspect_file, inspect_pdf
from tests.pdfgen import simple_pdf


def _encrypt(data: bytes, user: str) -> bytes:
    out = io.BytesIO()
    with pikepdf.open(io.BytesIO(data)) as pdf:
        pdf.save(out, encryption=pikepdf.Encryption(owner="owner-secret", user=user))
    return out.getvalue()


def _rejected(data: bytes, settings: ScannerSettings) -> RejectCode:
    with pytest.raises(IntakeError) as err:
        inspect_pdf(data, settings)
    return err.value.code


def test_normal_single_page(settings: ScannerSettings) -> None:
    result = inspect_pdf(simple_pdf(1), settings)
    assert result.page_count == 1
    assert [p.page for p in result.pages] == [1]
    assert len(result.sha256) == 64


def test_multi_page_keeps_page_numbers(settings: ScannerSettings) -> None:
    result = inspect_pdf(simple_pdf(12), settings)
    assert result.page_count == 12
    for number, page in enumerate(result.pages, start=1):
        assert page.page == page.info.page == page.render.page == number
        for ex in page.extractions:
            assert ex.page == number
            assert f"Page {number} of 12" in ex.text


def test_exactly_max_pages_is_allowed(settings: ScannerSettings) -> None:
    settings.max_pages = 5
    assert inspect_pdf(simple_pdf(5), settings).page_count == 5


def test_too_many_pages(settings: ScannerSettings) -> None:
    settings.max_pages = 5
    assert _rejected(simple_pdf(6), settings) == RejectCode.TOO_MANY_PAGES


def test_default_page_limit_is_30(settings: ScannerSettings) -> None:
    assert _rejected(simple_pdf(31, lines_per_page=1), settings) == RejectCode.TOO_MANY_PAGES


def test_oversized(settings: ScannerSettings) -> None:
    settings.max_file_mb = 0.001  # about 1 KB
    assert _rejected(simple_pdf(3), settings) == RejectCode.TOO_LARGE


def test_oversized_file_is_not_read(settings: ScannerSettings, tmp_path: Path) -> None:
    big = tmp_path / "big.pdf"
    with big.open("wb") as f:
        f.write(b"%PDF-1.7\n")
        f.seek(int(settings.max_file_bytes) + 10)
        f.write(b"\n")
    with pytest.raises(IntakeError) as err:
        inspect_file(big, settings)
    assert err.value.code == RejectCode.TOO_LARGE


def test_encrypted_with_user_password(settings: ScannerSettings) -> None:
    assert _rejected(_encrypt(simple_pdf(1), user="user-secret"), settings) == RejectCode.ENCRYPTED


def test_encrypted_owner_password_only(settings: ScannerSettings) -> None:
    assert _rejected(_encrypt(simple_pdf(1), user=""), settings) == RejectCode.ENCRYPTED


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(simple_pdf(2)[:300], id="truncated"),
        pytest.param(b"%PDF-1.7\n" + bytes(range(256)) * 20, id="garbage-after-header"),
        pytest.param(b"%PDF-1.7\n%%EOF\n", id="header-only"),
    ],
)
def test_corrupted(settings: ScannerSettings, data: bytes) -> None:
    assert _rejected(data, settings) == RejectCode.CORRUPTED


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(b"", id="empty"),
        pytest.param(b"\x89PNG\r\n\x1a\n" + b"\0" * 100, id="png"),
        pytest.param(b"Hello, this is plain text.", id="text"),
        pytest.param(b"<html>" + simple_pdf(1), id="header-not-at-start"),
    ],
)
def test_not_pdf(settings: ScannerSettings, data: bytes) -> None:
    assert _rejected(data, settings) == RejectCode.NOT_PDF


def test_rejection_message_has_no_document_text(settings: ScannerSettings) -> None:
    with pytest.raises(IntakeError) as err:
        inspect_pdf(_encrypt(simple_pdf(1), user="x"), settings)
    assert "test document" not in str(err.value)
