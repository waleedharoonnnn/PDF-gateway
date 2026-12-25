"""Gap 2: pages whose visible text cannot be cross-checked with the file's text."""

from __future__ import annotations

import pytest
from PIL import Image

import scanner.scan as scan_mod
from scanner.cache import MemoryCache
from scanner.compare.align import RawDiff
from scanner.compare.coverage import page_coverage, page_has_file_text
from scanner.compare.normalize import Token
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.models import (
    NOT_CROSS_CHECKED_NOTE,
    UNSURE_BLANK_NOTE,
    BBox,
    CrossCheck,
    DifferenceType,
    Extractor,
    OcrWord,
    PageExtraction,
    PageInfo,
    PageOcr,
    PageResult,
    RenderedPage,
    ScanResult,
    Verdict,
    VerdictReason,
)
from scanner.scan import scan_file
from tests.conftest import GENERATED

IMAGE = BBox(x0=72, y0=100, x1=372, y1=200)


def _page(text: str, image_boxes: list[BBox] | None = None) -> PageResult:
    render = RenderedPage(page=1, dpi=72, width_px=10, height_px=10, png=b"")
    return PageResult(
        page=1,
        info=PageInfo(page=1, width_pt=595, height_pt=842, rotation=0),
        extractions=[
            PageExtraction(page=1, extractor=Extractor.PDFIUM, text=text, words=None),
            PageExtraction(page=1, extractor=Extractor.PYPDF, text="", words=None, error="X"),
        ],
        render=render,
        image_boxes=image_boxes,
    )


def _ocr(*words: tuple[str, BBox]) -> PageOcr:
    return PageOcr(
        page=1,
        words=[OcrWord(text=t, bbox=b, conf=95, line=0) for t, b in words],
        engine="test",
    )


def _missing(box: BBox, whole_page: bool = False) -> RawDiff:
    tok = Token(text="Approved", key="approved", line=0, box=box)
    return RawDiff(
        DifferenceType.MISSING_TEXT,
        1,
        Extractor.PDFIUM,
        (tok,),
        (),
        frozenset(),
        whole_page=whole_page,
    )


WHITE = Image.new("RGB", (100, 100), "white")
IN_IMAGE = BBox(x0=100, y0=120, x1=160, y1=140)
OUTSIDE = BBox(x0=100, y0=400, x1=160, y1=420)


def test_file_text_ignores_failed_extractors_and_punctuation() -> None:
    assert not page_has_file_text(_page("  ... -- "))
    assert page_has_file_text(_page("Hello"))


def test_scan_page_is_ocr_only_and_drops_the_whole_page_difference(
    settings: ScannerSettings,
) -> None:
    hard = RawDiff(DifferenceType.HARD_TO_SEE_TEXT, 1, None, (), (), frozenset())
    diffs = [_missing(IN_IMAGE, whole_page=True), hard]
    cov = page_coverage(diffs, _page(""), _ocr(("Approved", IN_IMAGE)), _ocr(), WHITE, settings)
    assert cov.state == CrossCheck.OCR_ONLY
    assert cov.diffs == [hard]


def test_words_in_the_second_reading_only_still_count(settings: ScannerSettings) -> None:
    cov = page_coverage([], _page(""), _ocr(), _ocr(("Hi", IN_IMAGE)), WHITE, settings)
    assert cov.state == CrossCheck.OCR_ONLY


def test_blank_and_unsure_blank(settings: ScannerSettings) -> None:
    assert page_coverage([], _page(""), _ocr(), _ocr(), WHITE, settings).state == CrossCheck.BLANK
    inked = WHITE.copy()
    inked.paste((60, 60, 60), (10, 10, 40, 40))
    state = page_coverage([], _page(""), _ocr(), _ocr(), inked, settings).state
    assert state == CrossCheck.UNSURE_BLANK


def test_image_text_with_file_text_elsewhere_is_partly(settings: ScannerSettings) -> None:
    inside, outside = _missing(IN_IMAGE), _missing(OUTSIDE)
    cov = page_coverage(
        [inside, outside], _page("Minutes", [IMAGE]), _ocr(), _ocr(), WHITE, settings
    )
    assert cov.state == CrossCheck.PARTLY
    assert cov.diffs == [outside]  # text outside images is still a real difference
    assert cov.unchecked_boxes == [IN_IMAGE]


def test_unknown_image_boxes_keep_every_difference(settings: ScannerSettings) -> None:
    d = _missing(IN_IMAGE)
    cov = page_coverage([d], _page("Minutes", None), _ocr(), _ocr(), WHITE, settings)
    assert cov.state == CrossCheck.CHECKED and cov.diffs == [d]


# --- end to end ------------------------------------------------------------------------


def _scan(name: str, settings: ScannerSettings) -> ScanResult:
    return scan_file(GENERATED / name, settings, cache=MemoryCache(0))


@pytest.mark.tesseract
def test_scanned_page_needs_review_with_the_exact_reason(settings: ScannerSettings) -> None:
    result = _scan("scan_single.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.reasons == [VerdictReason.NOT_CROSS_CHECKED]
    page = result.pages[0]
    assert page.cross_check == CrossCheck.OCR_ONLY
    assert page.note == NOT_CROSS_CHECKED_NOTE == "Read by OCR only, not cross-checked."
    assert not any(f.type == DifferenceType.MISSING_TEXT for f in result.findings)
    assert result.safe_text[0].cross_checked is False
    assert "accepted" in result.safe_text[0].text


@pytest.mark.tesseract
def test_one_scanned_page_among_clean_pages_needs_review(settings: ScannerSettings) -> None:
    result = _scan("scan_one_of_four.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert VerdictReason.NOT_CROSS_CHECKED in result.reasons
    states = [p.cross_check for p in result.pages]
    checked, ocr_only = CrossCheck.CHECKED, CrossCheck.OCR_ONLY
    assert states == [checked, ocr_only, checked, checked]
    assert [s.cross_checked for s in result.safe_text] == [True, False, True, True]


@pytest.mark.tesseract
def test_truly_blank_page_passes(settings: ScannerSettings) -> None:
    result = _scan("clean_blank_page.pdf", settings)
    assert result.verdict == Verdict.PASSED
    assert result.pages[0].cross_check == CrossCheck.BLANK and result.pages[0].note is None


@pytest.mark.tesseract
def test_page_with_ink_but_no_words_needs_review(settings: ScannerSettings) -> None:
    result = _scan("unsure_blank_ink_only.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.reasons == [VerdictReason.NOT_CROSS_CHECKED]
    assert result.pages[0].cross_check == CrossCheck.UNSURE_BLANK
    assert result.pages[0].note == UNSURE_BLANK_NOTE


@pytest.mark.tesseract
def test_mixed_page_is_partly_checked(settings: ScannerSettings) -> None:
    result = _scan("mixed_text_and_image.pdf", settings)
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.reasons == [VerdictReason.NOT_CROSS_CHECKED]
    page = result.pages[0]
    assert page.cross_check == CrossCheck.PARTLY and page.unchecked_boxes
    assert page.note == NOT_CROSS_CHECKED_NOTE
    assert not result.findings  # shown as "could not be cross-checked", not as an attack


@pytest.mark.tesseract
def test_clean_file_still_passes(settings: ScannerSettings) -> None:
    result = _scan("clean_single.pdf", settings)
    assert result.verdict == Verdict.PASSED
    assert result.pages[0].cross_check == CrossCheck.CHECKED


@pytest.mark.tesseract
def test_coverage_error_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(scan_mod, "page_coverage", boom)
    result = _scan("scan_single.pdf", settings)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None
    assert result.rejected.code == RejectCode.INTERNAL_ERROR.value
