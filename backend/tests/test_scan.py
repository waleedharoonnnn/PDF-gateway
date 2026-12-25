"""End-to-end scans: attack samples, clean files, the 12-page file, and failing closed."""

from pathlib import Path

import pytest

import scanner.scan as scan_mod
from scanner.cache import MemoryCache
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.models import (
    CheckError,
    DifferenceType,
    Progress,
    ScanResult,
    ScanStep,
    Severity,
    Verdict,
    VerdictReason,
)
from scanner.ocr import OcrError
from scanner.scan import scan_file, scan_pdf
from tests.conftest import ATTACKS, GENERATED
from tests.pdfgen import simple_pdf

pytestmark = pytest.mark.tesseract

EXTRA, CHANGED, ORDER = (
    DifferenceType.EXTRA_TEXT,
    DifferenceType.CHANGED_TEXT,
    DifferenceType.CHANGED_ORDER,
)
ATTACK_SAMPLES = {
    ATTACKS / "font_mapping.pdf": (CHANGED, "DECLINED"),
    ATTACKS / "reading_order.pdf": (ORDER, "UN IT ED"),
    ATTACKS / "actualtext.pdf": (CHANGED, "900.00"),
    ATTACKS / "invisible_text.pdf": (EXTRA, "changed to ACCEPT"),
    GENERATED / "attack_font_mapping_paid_void.pdf": (CHANGED, "VOID"),
    GENERATED / "attack_reading_order_form_from.pdf": (ORDER, "F RO M"),
    GENERATED / "attack_actualtext_date.pdf": (CHANGED, "July"),
    GENERATED / "attack_invisible_mode7.pdf": (EXTRA, "payment was cancelled"),
}
CLEAN = sorted(GENERATED.glob("clean_*.pdf"))
_results: dict[Path, ScanResult] = {}


@pytest.fixture(scope="module")
def module_settings() -> ScannerSettings:
    return ScannerSettings(_env_file=None)  # type: ignore[call-arg]


def _scan(path: Path, settings: ScannerSettings) -> ScanResult:
    if path not in _results:
        _results[path] = scan_file(path, settings, cache=MemoryCache(0))
    return _results[path]


@pytest.mark.parametrize("path", list(ATTACK_SAMPLES), ids=lambda p: p.name)
def test_attack_samples_need_review(path: Path, module_settings: ScannerSettings) -> None:
    result = _scan(path, module_settings)
    kind, file_words = ATTACK_SAMPLES[path]
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert VerdictReason.DIFFERENCES in result.reasons
    assert any(f.type == kind and file_words in f.file_text for f in result.findings), [
        (f.type, f.file_text) for f in result.findings
    ]


@pytest.mark.parametrize("path", CLEAN, ids=lambda p: p.name)
def test_clean_files_pass(path: Path, module_settings: ScannerSettings) -> None:
    result = _scan(path, module_settings)
    assert result.verdict == Verdict.PASSED, [f.title for f in result.findings]
    assert result.reasons == [] and result.findings == []


def test_twelve_pages_reports_the_right_pages(module_settings: ScannerSettings) -> None:
    result = _scan(GENERATED / "attack_12_pages_two_hidden.pdf", module_settings)
    assert result.verdict == Verdict.NEEDS_REVIEW and result.page_count == 12
    # page 9: the extractor difference and the ActualText mismatch (gap 3)
    assert sorted({p for f in result.findings for p in f.pages}) == [4, 9]
    assert [p.page for p in result.pages if p.differences] == [4, 9]
    by_page = {f.pages[0]: f for f in result.findings}
    assert by_page[4].type == EXTRA and by_page[4].severity == Severity.HIGH
    assert by_page[9].title == "A number changes from 1,250.00 to 7,250.00"
    assert by_page[9].extractors == ["pypdfium2"]  # pypdf reads the drawn text
    assert all(f.boxes[0].box is not None for f in result.findings)


def test_findings_carry_static_signals(module_settings: ScannerSettings) -> None:
    result = _scan(ATTACKS / "invisible_text.pdf", module_settings)
    (finding,) = result.findings
    assert "invisible_text" in finding.signals
    assert finding.extractors == ["pypdfium2", "pypdf"]  # one finding for both extractors


def test_safe_text_comes_from_the_page_only(module_settings: ScannerSettings) -> None:
    hidden = _scan(ATTACKS / "invisible_text.pdf", module_settings)
    text = " ".join(p.text for p in hidden.safe_text)
    assert "REJECT" in text and "ACCEPT" not in text
    amount = _scan(ATTACKS / "actualtext.pdf", module_settings)
    assert "100.00" in amount.safe_text[0].text and "900.00" not in amount.safe_text[0].text
    twelve = _scan(GENERATED / "attack_12_pages_two_hidden.pdf", module_settings)
    assert [p.page for p in twelve.safe_text] == list(range(1, 13))


def test_progress_is_reported(settings: ScannerSettings) -> None:
    seen: list[Progress] = []
    scan_pdf(simple_pdf(3), settings, on_progress=seen.append, cache=MemoryCache(0))
    steps = [p.step for p in seen]
    assert steps[0] == ScanStep.READING and steps[-1] == ScanStep.DONE
    assert Progress(step=ScanStep.OCR, done=3, total=3) in seen
    assert Progress(step=ScanStep.COMPARING, done=3, total=3) in seen


def test_cache_hit_gives_the_same_result(settings: ScannerSettings) -> None:
    cache = MemoryCache(10)
    first = scan_pdf(simple_pdf(2), settings, cache=cache)
    assert len(cache) == 4  # two pages, two resolutions each
    second = scan_pdf(simple_pdf(2), settings, cache=cache)
    varies = {"seconds", "timings"}
    assert first.model_dump(exclude=varies) == second.model_dump(exclude=varies)


def test_timings_cover_every_step(module_settings: ScannerSettings) -> None:
    from scanner.scan import TIMING_STEPS

    result = _scan(GENERATED / "clean_single.pdf", module_settings)
    assert tuple(result.timings) == TIMING_STEPS
    assert all(v >= 0 for v in result.timings.values())
    assert result.timings["ocr_pages"] > 0 and result.timings["read"] > 0
    # the steps are measured one after another, so they cannot add up to more than the total
    assert sum(result.timings.values()) <= result.seconds + 0.01
    assert scan_pdf(b"not a pdf", module_settings).timings == {}  # blocked: no steps


# --- failing closed: none of these may ever pass ---------------------------------------


def test_rejected_file_is_blocked(settings: ScannerSettings) -> None:
    result = scan_pdf(b"not a pdf", settings)
    assert result.verdict == Verdict.BLOCKED and result.rejected is not None
    assert result.rejected.code == RejectCode.NOT_PDF and result.reasons == [VerdictReason.REJECTED]


def test_too_large_file_is_blocked_without_reading(
    tmp_path: Path, settings: ScannerSettings
) -> None:
    big = tmp_path / "big.pdf"
    big.write_bytes(b"%PDF-" + b"0" * 2_000_000)
    small = settings.model_copy(update={"max_file_mb": 1.0})
    result = scan_file(big, small)
    assert result.verdict == Verdict.BLOCKED and result.size_bytes == big.stat().st_size
    assert result.rejected is not None and result.rejected.code == RejectCode.TOO_LARGE


@pytest.mark.parametrize(
    "error",
    [
        OcrError(RejectCode.OCR_UNAVAILABLE, "x"),
        OcrError(RejectCode.OCR_TIMEOUT, "x"),
        RuntimeError("unexpected"),
    ],
)
def test_ocr_problems_are_blocked(
    error: Exception, settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise error

    monkeypatch.setattr(scan_mod, "ocr_pages", broken)
    result = scan_pdf(simple_pdf(1), settings)
    assert result.verdict == Verdict.BLOCKED and result.rejected is not None
    assert result.page_count == 1 and result.safe_text == [] and result.findings == []


def test_missing_tesseract_is_blocked(settings: ScannerSettings) -> None:
    bad = settings.model_copy(update={"tesseract_cmd": "C:/nowhere/tesseract.exe"})
    result = scan_pdf(simple_pdf(1), bad, cache=MemoryCache(0))
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == RejectCode.OCR_UNAVAILABLE


def test_comparison_error_is_blocked(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object) -> None:
        raise ValueError

    monkeypatch.setattr(scan_mod, "compare_page", broken)
    result = scan_pdf(simple_pdf(1), settings)
    assert result.verdict == Verdict.BLOCKED
    assert result.rejected is not None and result.rejected.code == RejectCode.INTERNAL_ERROR


def test_low_ocr_confidence_needs_review(settings: ScannerSettings) -> None:
    strict = settings.model_copy(update={"ocr_min_page_conf": 100.0})
    result = scan_pdf(simple_pdf(1), strict, cache=MemoryCache(0))
    assert result.verdict == Verdict.NEEDS_REVIEW
    assert result.reasons == [VerdictReason.LOW_OCR_CONFIDENCE] and result.pages[0].low_confidence


def test_check_error_needs_review(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Checks run in the sandbox worker (another process), so add the error to its result.
    import scanner.pipeline as pipeline

    real = pipeline.inspect_pdf

    def inspect_with_error(data, settings=None, on_page=None):  # type: ignore[no-untyped-def]
        result = real(data, settings, on_page)
        for page in result.pages:
            page.check_errors = [CheckError(page=page.page, check="fonts", error="X")]
        return result

    monkeypatch.setattr(scan_mod, "inspect_pdf", inspect_with_error)
    result = scan_pdf(simple_pdf(1), settings, cache=MemoryCache(0))
    assert result.verdict == Verdict.NEEDS_REVIEW and result.reasons == [VerdictReason.CHECK_ERROR]


def test_compare_limit_needs_review(settings: ScannerSettings) -> None:
    tight = settings.model_copy(update={"max_compare_tokens": 10})
    result = scan_pdf(simple_pdf(1, lines_per_page=5), tight, cache=MemoryCache(0))
    assert result.verdict == Verdict.NEEDS_REVIEW and VerdictReason.COMPARE_LIMIT in result.reasons
