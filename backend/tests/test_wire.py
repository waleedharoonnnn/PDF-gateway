"""The worker's replies are JSON and raw bytes, validated by the caller (batch 7).

A worker taken over by a crafted PDF must not be able to run code in the caller, use up
its memory with a huge image, or show the user arbitrary text."""

from __future__ import annotations

import struct
import zlib
from collections.abc import Callable
from typing import Any

import pytest

from scanner import wire
from scanner.config import ScannerSettings
from scanner.errors import IntakeError, RejectCode
from scanner.pipeline import decode_page, inspect_pdf
from scanner.sandbox import run_worker
from tests import sandbox_targets as t
from tests.pdfgen import Page, build_pdf


def _run(target: Callable[..., None], **kw: Any) -> tuple[int, list[Any]]:
    return run_worker(
        target, (), base_timeout_s=10, page_timeout_s=5, total_timeout=lambda n: 30, **kw
    )


@pytest.mark.parametrize(
    "target", [t.sends_pickle, t.blob_without_decoder, t.nan_header, t.extra_page]
)
def test_malformed_replies_fail_closed(target: Callable[..., None]) -> None:
    with pytest.raises(IntakeError) as err:
        _run(target)
    assert err.value.code == RejectCode.INTERNAL_ERROR


def test_oversized_frame_is_refused_unread() -> None:
    with pytest.raises(IntakeError) as err:
        _run(t.oversized_frame, max_blob_bytes=1024 * 1024)
    assert err.value.code == RejectCode.INTERNAL_ERROR


def test_worker_error_is_sanitised() -> None:
    with pytest.raises(IntakeError) as err:
        _run(t.fake_error)
    assert err.value.code == RejectCode.INTERNAL_ERROR  # unknown code
    assert err.value.message == "Hi there"  # no bidi override or control characters


def _png(width: int, height: int) -> bytes:
    """A PNG header claiming this size (the body is never decoded by the check)."""
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    chunk = b"IHDR" + ihdr
    return (
        wire.PNG_SIGNATURE
        + struct.pack(">I", len(ihdr))
        + chunk
        + struct.pack(">I", zlib.crc32(chunk))
    )


def test_png_that_lies_about_its_size_is_refused() -> None:
    with pytest.raises(wire.ProtocolError):
        wire.check_png(_png(5000, 5000), 100, 100, 10**9)


def test_png_over_the_pixel_limit_is_refused() -> None:
    with pytest.raises(wire.ProtocolError):
        wire.check_png(_png(20000, 20000), 20000, 20000, 40_000_000)


def test_not_a_png_is_refused() -> None:
    with pytest.raises(wire.ProtocolError):
        wire.png_size(b"GIF89a" + b"\0" * 30)


def test_real_scan_round_trips(settings: ScannerSettings) -> None:
    result = inspect_pdf(build_pdf([Page.text_lines(["Round trip"])]), settings)
    page = result.pages[0]
    assert page.render.png.startswith(wire.PNG_SIGNATURE)
    assert wire.png_size(page.render.png) == (page.render.width_px, page.render.height_px)
    assert any("Round" in w.text for e in page.extractions for w in e.words)


def test_decode_page_rejects_a_bomb_in_valid_json(settings: ScannerSettings) -> None:
    good = inspect_pdf(build_pdf([Page.text_lines(["Bomb"])]), settings).pages[0]
    data = good.model_dump(mode="json")
    blobs = [good.render.png] + ([good.render_second.png] if good.render_second else [])
    # The worker claims a small render but sends a huge PNG.
    blobs[0] = _png(30000, 30000)
    with pytest.raises(wire.ProtocolError):
        decode_page(data, blobs, settings)


def test_decode_page_rejects_missing_images(settings: ScannerSettings) -> None:
    good = inspect_pdf(build_pdf([Page.text_lines(["Count"])]), settings).pages[0]
    with pytest.raises(wire.ProtocolError):
        decode_page(good.model_dump(mode="json"), [good.render.png], settings)


def test_worker_drops_secrets_from_its_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from scanner.pipeline import scrub_environment

    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    monkeypatch.setenv("BLOB_READ_WRITE_TOKEN", "secret")
    monkeypatch.setenv("GATEWAY_ANYTHING", "secret")
    import os

    saved = dict(os.environ)
    try:
        scrub_environment()
        assert "DATABASE_URL" not in os.environ
        assert "BLOB_READ_WRITE_TOKEN" not in os.environ
        assert "GATEWAY_ANYTHING" not in os.environ
        assert "PATH" in os.environ or "Path" in os.environ
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_worker_process_cannot_see_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret")
    _, pages = run_worker(
        t.report_environment, (), base_timeout_s=30, page_timeout_s=30, total_timeout=lambda n: 60
    )
    assert pages == [False]
