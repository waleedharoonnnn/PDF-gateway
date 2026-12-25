"""End-to-end: hard-to-see text, two OCR readings, and failing closed in the new steps."""

from pathlib import Path

import pytest

import scanner.ocr as ocr_mod
import scanner.scan as scan_mod
from scanner.cache import MemoryCache
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.models import DifferenceType, OcrWord, PageOcr, ScanResult, Verdict, VerdictReason
from scanner.ocr import OcrError
from scanner.scan import scan_file, scan_pdf
from tests.conftest import GENERATED
from tests.pdfgen import simple_pdf

pytestmark = pytest.mark.tesseract

HARD, DISAGREE = DifferenceType.HARD_TO_SEE_TEXT, DifferenceType.OCR_DISAGREEMENT


def _scan(name: str, settings: ScannerSettings) -> ScanResult:
    return scan_file(GENERATED / name, settings, cache=MemoryCache(0))


@pytest.mark.parametrize(
    ("name", "note", "words"),
    [
        ("attack_faint_pdf_text.pdf", "Very faint", "not refundable"),
        ("attack_tiny_pdf_text.pdf", "Very small", "not refundable"),
        ("attack_faint_image_text.pdf", "Very faint", "450 EUR"),
        ("attack_tiny_image_text.pdf", "Very small", "450 EUR"),
    ],
)
def test_hard_to_see_text_needs_review(
    name: str, note: str, words: str, settings: ScannerSettings
) -> None:
    result = _scan(name, settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert VerdictReason.HARD_TO_SEE_TEXT in result.reasons
    hard = [f for f in result.findings if f.type == HARD]
    assert hard and any(f.title.startswith(note) and words in f.title for f in hard)


def test_faint_pdf_text_stays_out_of_the_safe_text(settings: ScannerSettings) -> None:
    text = _scan("attack_faint_pdf_text.pdf", settings).safe_text[0].text
    assert "deposit is held" in text and "not refundable" not in text


def test_faint_image_text_is_marked_in_the_safe_text(settings: ScannerSettings) -> None:
    page = _scan("attack_faint_image_text.pdf", settings).safe_text[0]
    assert page.text == "[hard to see: Refund total 450 EUR]" and page.hard_to_see == 1


def test_tiny_image_text_read_at_one_resolution_is_uncertain(settings: ScannerSettings) -> None:
    result = _scan("attack_tiny_image_text.pdf", settings)
    assert VerdictReason.OCR_DISAGREEMENT in result.reasons
    page = result.safe_text[0]
    assert "[uncertain: (nothing) | Refund total 450 EUR]" in page.text and page.uncertain == 1


def _second_reading_says(monkeypatch: pytest.MonkeyPatch, old: str, new: str) -> None:
    real = scan_mod.ocr_pages

    def changed(*args, **kwargs):  # type: ignore[no-untyped-def]
        readings: list[PageOcr] = real(*args, **kwargs)
        out = list(readings)
        for i in range(1, len(out), 2):  # every second reading (300 DPI)
            words = [
                OcrWord(
                    text=new if w.text == old else w.text, bbox=w.bbox, conf=w.conf, line=w.line
                )
                for w in out[i].words
            ]
            out[i] = out[i].model_copy(update={"words": words})
        return out

    monkeypatch.setattr(scan_mod, "ocr_pages", changed)


def test_different_readings_need_review(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _second_reading_says(monkeypatch, "2", "7")  # "Line 2 of ..." read as "Line 7 of ..."
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.reasons == [VerdictReason.OCR_DISAGREEMENT]
    found = [f for f in result.findings if f.type == DISAGREE]
    assert len(found) == 1 and found[0].page_text == "2" and found[0].file_text == "7"
    assert "[uncertain: 2 | 7]" in result.safe_text[0].text


def test_ocr_noise_between_readings_still_passes(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _second_reading_says(monkeypatch, "document.", "docurnent.")
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.PASSED and result.safe_text[0].uncertain == 0


def test_clean_pdf_still_passes(settings: ScannerSettings) -> None:
    result = scan_pdf(simple_pdf(2), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.PASSED and result.findings == []
    assert all(p.uncertain == 0 and p.hard_to_see == 0 for p in result.safe_text)


# --- failing closed in the new steps: none of these may pass ------------------------------


def test_second_pass_timeout_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ocr_mod._tesseract

    def slow_at_300(cmd: str, png: bytes, page: int, dpi: int, s: ScannerSettings) -> str:
        if dpi == settings.ocr_second_dpi:
            raise OcrError(RejectCode.OCR_TIMEOUT, "OCR took too long.")
        return real(cmd, png, page, dpi, s)

    monkeypatch.setattr(ocr_mod, "_tesseract", slow_at_300)
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == RejectCode.OCR_TIMEOUT


def test_missing_second_reading_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = scan_mod.ocr_pages
    monkeypatch.setattr(scan_mod, "ocr_pages", lambda *a, **k: real(*a, **k)[:-1])
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.BLOCKED


def test_missing_second_render_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = scan_mod.inspect_pdf

    def without_second(data, settings=None, on_page=None):  # type: ignore[no-untyped-def]
        result = real(data, settings, on_page)
        for page in result.pages:
            page.render_second = None
        return result

    monkeypatch.setattr(scan_mod, "inspect_pdf", without_second)
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.BLOCKED


@pytest.mark.parametrize("step", ["ocr_hard_to_see", "static_hard_to_see", "compare_readings"])
def test_error_in_a_new_check_is_blocked(
    step: str, settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise ValueError

    monkeypatch.setattr(scan_mod, step, broken)
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == RejectCode.INTERNAL_ERROR


def test_fixtures_exist() -> None:
    for name in (
        "attack_faint_pdf_text.pdf",
        "attack_tiny_pdf_text.pdf",
        "attack_faint_image_text.pdf",
        "attack_tiny_image_text.pdf",
    ):
        assert Path(GENERATED / name).is_file()
