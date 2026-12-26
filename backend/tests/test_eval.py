"""Tests for eval.py: grouping, counting, outside folders, failing closed, privacy."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

import eval as ev
from scanner.config import ScannerSettings
from scanner.models import (
    DifferenceType,
    Finding,
    PageSummary,
    ScanResult,
    Severity,
    Verdict,
    VerdictReason,
)
from tests.conftest import GENERATED

PRIVATE_NAME = "private-contract-name"
PRIVATE_TEXT = "secret words from the document"


def fake_result(
    verdict: Verdict = Verdict.PASSED,
    types: list[DifferenceType] | None = None,
    pages: int = 1,
) -> ScanResult:
    findings = [
        Finding(
            id=f"f{i}",
            type=t,
            severity=Severity.LOW,
            pages=[1],
            boxes=[],
            page_text=PRIVATE_TEXT,
            file_text="",
            extractors=[],
            title=f"Title quoting {PRIVATE_TEXT}",
            explanation="",
        )
        for i, t in enumerate(types or [])
    ]
    return ScanResult(
        scanner_version="test",
        sha256="ab" * 32,
        size_bytes=100,
        page_count=pages,
        verdict=verdict,
        reasons=[VerdictReason.DIFFERENCES] if findings else [],
        findings=findings,
        pages=[
            PageSummary(page=n, differences=0, ocr_mean_conf=90, low_confidence=False)
            for n in range(1, pages + 1)
        ],
        seconds=2.0 * pages,
        timings={"read": 0.5, "hard_to_see": 0.1},
    )


def sample(group: str, trusted: bool = True) -> ev.Sample:
    return ev.Sample(Path(f"{PRIVATE_NAME}.pdf"), group, "label" if trusted else "ext-001", trusted)


# --- built-in files ---------------------------------------------------------------------


def test_builtin_samples_cover_every_group() -> None:
    samples = ev.builtin_samples()
    groups = {s.group for s in samples}
    assert groups == {ev.ATTACK, ev.CLEAN, ev.UNCHECKED}
    assert all(s.path.is_file() and s.trusted for s in samples)
    clean = [s for s in samples if s.group == ev.CLEAN]
    assert len([s for s in clean if s.path.parent == ev.EVAL_CLEAN]) >= 25
    attacks = {s.path.name for s in samples if s.group == ev.ATTACK}
    assert {"font_mapping.pdf", "attack_actualtext_struct.pdf"} <= attacks
    assert not any(s.path.name.startswith("attack_") for s in clean)


def test_external_samples_are_labelled_without_names(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    for name in (f"{PRIVATE_NAME}.pdf", "sub/other.PDF", "notes.txt"):
        (tmp_path / name).write_bytes(b"%PDF-1.4")
    found = ev.external_samples([tmp_path], ev.ATTACK, 0)
    assert [s.label for s in found] == ["ext-001", "ext-002"]  # recursive, any case, no .txt
    assert not any(s.trusted for s in found)


# --- counting ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("group", "verdict", "outcome"),
    [
        (ev.ATTACK, Verdict.NEEDS_REVIEW, "detected"),
        (ev.ATTACK, Verdict.PASSED, "missed"),
        (ev.ATTACK, Verdict.BLOCKED, "blocked"),
        (ev.CLEAN, Verdict.PASSED, "passed"),
        (ev.CLEAN, Verdict.NEEDS_REVIEW, "false alarm"),
        (ev.CLEAN, Verdict.BLOCKED, "blocked"),
        (ev.UNCHECKED, Verdict.NEEDS_REVIEW, "as expected"),
        (ev.UNCHECKED, Verdict.PASSED, "unexpected"),
    ],
)
def test_outcomes(group: str, verdict: Verdict, outcome: str, settings: ScannerSettings) -> None:
    r = ev.run_one(sample(group), settings, lambda p, s: fake_result(verdict))
    assert r.outcome == outcome


def test_scanner_exception_is_an_error_never_a_pass(settings: ScannerSettings) -> None:
    def boom(path: Path, s: ScannerSettings) -> ScanResult:
        raise RuntimeError(PRIVATE_TEXT)

    for group in (ev.ATTACK, ev.CLEAN):
        r = ev.run_one(sample(group), settings, boom)
        assert r.verdict == "error" and r.outcome == "error"
        assert r.rejected == "RuntimeError"  # type name only, never the message
        assert PRIVATE_TEXT not in ev.report([r])


def test_summary_counts(settings: ScannerSettings) -> None:
    results = [
        ev.run_one(sample(ev.ATTACK), settings, lambda p, s: fake_result(Verdict.NEEDS_REVIEW)),
        ev.run_one(sample(ev.ATTACK), settings, lambda p, s: fake_result(Verdict.PASSED)),
        ev.run_one(sample(ev.CLEAN), settings, lambda p, s: fake_result(Verdict.PASSED, pages=3)),
        ev.run_one(
            sample(ev.CLEAN),
            settings,
            lambda p, s: fake_result(Verdict.NEEDS_REVIEW, [DifferenceType.HARD_TO_SEE_TEXT]),
        ),
    ]
    rows = {r[0]: r for r in ev.summary_rows(results)}
    #                     files pages expected        good misses false blocked s/page
    assert rows[ev.ATTACK] == ["attack", "2", "2", "needs_review", "1", "1", "0", "0", "2.00"]
    assert rows[ev.CLEAN] == ["clean", "2", "4", "passed", "1", "0", "1", "0", "2.00"]
    text = ev.report(results)
    assert "[missed] label" in text and "[false alarm] label" in text
    assert "hard_to_see_text x1" in text


def test_gap_counts_and_image_attribution(settings: ScannerSettings) -> None:
    hard, dis = DifferenceType.HARD_TO_SEE_TEXT, DifferenceType.OCR_DISAGREEMENT

    def scan(path: Path, s: ScannerSettings) -> ScanResult:
        if s.image_ocr_min_side_px > 10_000:  # image OCR off: the image findings go away
            return fake_result(Verdict.NEEDS_REVIEW, [hard])
        return fake_result(Verdict.NEEDS_REVIEW, [hard, hard, dis])

    (r,) = ev.evaluate([sample(ev.CLEAN)], settings, scan)
    assert r.gap == {"hard_to_see_text": 1, "image_ocr": 2}
    rows = {row[0]: row for row in ev.gap_rows([r])}
    assert rows[ev.GAP_SIGNALS["image_ocr"]][1:3] == ["1 of 1", "2"]
    assert rows[ev.GAP_SIGNALS["hard_to_see_text"]][3] == "0.100"  # 0.1 s over 1 page


def test_not_cross_checked_pages_are_counted(settings: ScannerSettings) -> None:
    result = fake_result(Verdict.NEEDS_REVIEW, pages=2)
    result.pages[1].note = "Read by OCR only, not cross-checked."
    result.pages[0].actualtext_unchecked = 2
    assert ev.gap_counts(result) == {"not_cross_checked": 1, "actualtext_unchecked": 2}


# --- privacy ----------------------------------------------------------------------------


def test_outside_files_never_show_names_or_text(settings: ScannerSettings) -> None:
    r = ev.run_one(
        sample(ev.CLEAN, trusted=False),
        settings,
        lambda p, s: fake_result(Verdict.NEEDS_REVIEW, [DifferenceType.EXTRA_TEXT]),
    )
    assert r.label == "ext-001 (abababab)" and r.titles == []
    out = ev.report([r]) + ev.to_json([r], None)
    assert PRIVATE_NAME not in out and PRIVATE_TEXT not in out
    assert json.loads(ev.to_json([r], None))["files"][0]["outcome"] == "false alarm"


def test_repo_files_show_titles(settings: ScannerSettings) -> None:
    r = ev.run_one(
        sample(ev.CLEAN),
        settings,
        lambda p, s: fake_result(Verdict.NEEDS_REVIEW, [DifferenceType.EXTRA_TEXT]),
    )
    assert PRIVATE_TEXT in ev.report([r])  # harmless fixture text helps find the cause


def test_dpi_cost_refuses_outside_files(tmp_path: Path, settings: ScannerSettings) -> None:
    outside = tmp_path / "x.pdf"
    outside.write_bytes(b"%PDF-1.4")
    with pytest.raises(ValueError, match="repo fixtures only"):
        ev.dpi_cost([outside], settings)


# --- command line -----------------------------------------------------------------------


def test_missing_folder_does_not_echo_the_path(capsys: pytest.CaptureFixture[str]) -> None:
    assert ev.main(["--attacks", f"C:/nowhere/{PRIVATE_NAME}"]) == 2
    captured = capsys.readouterr()
    assert PRIVATE_NAME not in captured.out + captured.err


def test_empty_folder(tmp_path: Path) -> None:
    assert ev.main(["--clean", str(tmp_path)]) == 2


@pytest.mark.tesseract
def test_outside_folder_end_to_end(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    shutil.copy(GENERATED / "clean_single.pdf", tmp_path / f"{PRIVATE_NAME}.pdf")
    shutil.copy(GENERATED / "attack_invisible_mode7.pdf", tmp_path / "b.pdf")
    out_json = tmp_path / "out.json"
    code = ev.main(["--clean", str(tmp_path), "--json", str(out_json), "--strict", "--quiet"])
    captured = capsys.readouterr()
    assert code == 1  # the attack copied into the clean folder is a false alarm
    assert PRIVATE_NAME not in captured.out + captured.err + out_json.read_text()
    assert "payment was cancelled" not in captured.out + out_json.read_text()
    files = json.loads(out_json.read_text())["files"]
    assert sorted(f["outcome"] for f in files) == ["false alarm", "passed"]
    assert all(f["timings"] for f in files)


@pytest.mark.tesseract
def test_fail_on_miss_fails_only_on_a_missed_attack(tmp_path: Path) -> None:
    attacks, clean = tmp_path / "attacks", tmp_path / "clean"
    attacks.mkdir()
    clean.mkdir()
    shutil.copy(GENERATED / "attack_invisible_mode7.pdf", clean / "a.pdf")  # a false alarm
    assert ev.main(["--clean", str(clean), "--fail-on-miss", "--quiet"]) == 0
    shutil.copy(GENERATED / "clean_single.pdf", attacks / "b.pdf")  # an attack that passes
    assert ev.main(["--attacks", str(attacks), "--fail-on-miss", "--quiet"]) == 1


def test_report_survives_any_character(settings: ScannerSettings) -> None:
    def odd(path: Path, s: ScannerSettings) -> ScanResult:
        result = fake_result(Verdict.NEEDS_REVIEW, [DifferenceType.EXTRA_TEXT])
        result.findings[0].title = "odd \ufffe and \u2603 text"
        return result

    r = ev.run_one(sample(ev.CLEAN), settings, odd)
    text = ev.report([r])
    text.encode("utf-8", errors="replace")  # what main() prints with
    assert "\ufffe" in text
