"""The check runner: every check runs, failures are recorded, fixtures give expected signals."""

import logging

import pytest

import scanner.checks as checks
from scanner.checks import CHECKS, CONTEXT, Check
from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity, StaticFinding
from scanner.pipeline import inspect_file, inspect_pdf
from tests.conftest import ATTACKS, GENERATED, page_checks
from tests.pdfgen import simple_pdf

EXPECTED = {
    ATTACKS / "actualtext.pdf": FindingType.ACTUAL_TEXT,
    ATTACKS / "font_mapping.pdf": FindingType.FONT_MAP_MISMATCH,
    ATTACKS / "invisible_text.pdf": FindingType.INVISIBLE_TEXT,
    GENERATED / "attack_actualtext_date.pdf": FindingType.ACTUAL_TEXT,
    GENERATED / "attack_font_mapping_paid_void.pdf": FindingType.FONT_MAP_MISMATCH,
    GENERATED / "attack_invisible_mode7.pdf": FindingType.INVISIBLE_TEXT,
}
# Reading order leaves no trace in the file structure; the batch 3 comparison catches it.
READING_ORDER = [ATTACKS / "reading_order.pdf", GENERATED / "attack_reading_order_form_from.pdf"]
CLEAN = sorted(GENERATED.glob("clean_*.pdf"))


def test_registry() -> None:
    names = [c.name for c in CHECKS]
    assert len(names) == 8 and len(set(names)) == 8


def test_crashing_check_is_recorded_and_others_still_run(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(ctx: object) -> list[StaticFinding]:
        raise ValueError("document bytes could be quoted here")

    captured: list[object] = []
    real_run = checks.run_checks

    def spy(ctx, checks_: tuple[Check, ...] = CHECKS):  # type: ignore[no-untyped-def]
        captured.append(ctx)
        return real_run(ctx, (Check("boom", boom), *checks_))

    monkeypatch.setattr(checks, "run_checks", spy)
    findings, errors = page_checks((ATTACKS / "actualtext.pdf").read_bytes(), settings)
    assert [(e.check, e.error) for e in errors] == [("boom", "ValueError")]
    assert any(f.type == FindingType.ACTUAL_TEXT for f in findings)
    # Only the exception type is kept, never its message.
    assert "document" not in errors[0].model_dump_json()


def test_context_failure_is_an_error(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*args: object) -> None:
        raise RuntimeError

    monkeypatch.setattr(checks, "build_context", broken)
    findings, errors = page_checks(simple_pdf(1), settings)
    assert findings == [] and [e.check for e in errors] == [CONTEXT]


def test_without_pikepdf_structure_checks_error(
    settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    import scanner.intake as intake

    monkeypatch.setattr(intake, "_open_pike", lambda data, count: None)
    _, errors = page_checks(simple_pdf(1), settings)
    assert sorted(e.check for e in errors) == ["fonts", "layers"]


@pytest.mark.parametrize("path", list(EXPECTED), ids=lambda p: p.name)
def test_attack_fixtures_flagged_through_pipeline(path, settings: ScannerSettings) -> None:  # type: ignore[no-untyped-def]
    page = inspect_file(path, settings).pages[0]
    assert page.check_errors == []
    assert EXPECTED[path] in {f.type for f in page.static_findings}


@pytest.mark.parametrize("path", READING_ORDER, ids=lambda p: p.name)
def test_reading_order_is_not_a_static_signal(path, settings: ScannerSettings) -> None:  # type: ignore[no-untyped-def]
    findings, errors = page_checks(path.read_bytes(), settings)
    assert findings == [] and errors == []


@pytest.mark.parametrize("path", CLEAN, ids=lambda p: p.name)
def test_clean_fixtures_have_no_signals_above_low(path, settings: ScannerSettings) -> None:  # type: ignore[no-untyped-def]
    for page in inspect_file(path, settings).pages:
        assert page.check_errors == []
        assert all(f.severity == Severity.LOW for f in page.static_findings)


def test_findings_carry_page_numbers(settings: ScannerSettings) -> None:
    from tests.pdfgen import Page, build_pdf

    pages = [Page.text_lines(["Clean"]), Page(content="BT /F1 12 Tf 3 Tr 72 700 Td (Hidden) Tj ET")]
    result = inspect_pdf(build_pdf(pages), settings)
    assert result.pages[0].static_findings == []
    assert [f.page for f in result.pages[1].static_findings] == [2]


def test_checks_log_nothing(settings: ScannerSettings, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        page_checks((ATTACKS / "invisible_text.pdf").read_bytes(), settings)
    assert not any("ACCEPT" in r.getMessage() for r in caplog.records)
