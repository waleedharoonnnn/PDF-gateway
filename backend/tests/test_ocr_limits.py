"""Tesseract runs with memory and CPU limits and without the app's secrets (batch 7)."""

from __future__ import annotations

import subprocess
import sys
from typing import Any

import pytest

from scanner import ocr
from scanner.config import ScannerSettings
from scanner.limits import LimitsUnavailableError, limit_child

supported = pytest.mark.skipif(
    not (sys.platform == "win32" or sys.platform.startswith("linux")),
    reason="limits are only implemented for Windows and Linux",
)


def test_ocr_environment_has_no_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "secret")
    env = ocr._env()
    assert "DATABASE_URL" not in env and "BLOB_READ_WRITE_TOKEN" not in env
    assert env["OMP_THREAD_LIMIT"] == "1"


@supported
def test_child_over_memory_limit_is_stopped() -> None:
    # Waits for stdin (like Tesseract), then tries to take 2 GB.
    code = "import sys; sys.stdin.read(); x = bytearray(2 * 1024 ** 3); print('allocated')"
    with subprocess.Popen(  # noqa: S603 (fixed command)
        [sys.executable, "-c", code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as proc:
        limit_child(proc, 256, 30)
        out, _ = proc.communicate(b"", timeout=60)
    assert proc.returncode != 0 and b"allocated" not in out


@supported
@pytest.mark.tesseract
def test_tesseract_gets_limits(monkeypatch: pytest.MonkeyPatch, settings: ScannerSettings) -> None:
    calls: list[tuple[int, int]] = []
    real = ocr.limit_child

    def spy(proc: Any, memory_mb: int, cpu_seconds: int) -> None:
        calls.append((memory_mb, cpu_seconds))
        real(proc, memory_mb, cpu_seconds)

    monkeypatch.setattr(ocr, "limit_child", spy)
    cmd = ocr.find_tesseract(settings)
    from scanner.pipeline import inspect_pdf
    from tests.pdfgen import Page, build_pdf

    render = inspect_pdf(build_pdf([Page.text_lines(["Limited"])]), settings).pages[0].render
    result = ocr.ocr_page(cmd, render, settings, "e")
    assert any("Limited" in w.text for w in result.words)
    assert calls and calls[0] == (settings.ocr_memory_mb, 60)


@pytest.mark.tesseract
def test_ocr_refuses_when_limits_fail(
    monkeypatch: pytest.MonkeyPatch, settings: ScannerSettings
) -> None:
    def broken(proc: Any, memory_mb: int, cpu_seconds: int) -> None:
        raise LimitsUnavailableError("no")

    monkeypatch.setattr(ocr, "limit_child", broken)
    cmd = ocr.find_tesseract(settings)
    from scanner.pipeline import inspect_pdf
    from tests.pdfgen import Page, build_pdf

    render = inspect_pdf(build_pdf([Page.text_lines(["No limits"])]), settings).pages[0].render
    with pytest.raises(ocr.OcrError) as err:
        ocr.ocr_page(cmd, render, settings, "e")
    assert err.value.code.value == "ocr_failed"
