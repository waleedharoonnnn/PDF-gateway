"""Evaluate the scanner on folders of attack and clean PDFs.

Run from backend/:

    uv run python eval.py                          # the repo's own sample files
    uv run python eval.py --attacks C:/samples     # an outside folder of attack files
    uv run python eval.py --clean D:/clean --attacks C:/samples --with-builtin
    uv run python eval.py --dpi-cost --json results.json

Expected verdicts: attack files should come out NEEDS_REVIEW; clean files PASSED; the
"unchecked" files (scans, image-only words, unplaceable labels) NEEDS_REVIEW because
they could not be fully cross-checked. A PASSED attack is a miss; anything but PASSED on
a clean file is a false alarm. BLOCKED is counted on its own: it is never a pass, but it
is not a detection either.

Outside folders are untrusted: their files are labelled by number and hash, never by
name, and no document text (finding titles quote it) is printed or written for them.
The repo's own fixtures are harmless generated files, so their names and titles are shown.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from scanner import __version__
from scanner.cache import MemoryCache
from scanner.config import ScannerSettings, get_settings
from scanner.models import DifferenceType, RenderedPage, ScanResult, Verdict
from scanner.scan import TIMING_STEPS, scan_file

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
ATTACKS = FIXTURES / "attacks"
GENERATED = FIXTURES / "generated"
EVAL_CLEAN = FIXTURES / "eval" / "clean"

ATTACK, CLEAN, UNCHECKED = "attack", "clean", "unchecked"
EXPECTED = {ATTACK: Verdict.NEEDS_REVIEW, CLEAN: Verdict.PASSED, UNCHECKED: Verdict.NEEDS_REVIEW}
UNCHECKED_FILES = [
    "scan_single.pdf",
    "scan_one_of_four.pdf",
    "unsure_blank_ink_only.pdf",
    "mixed_text_and_image.pdf",
    "actualtext_unplaced.pdf",
]

# What the gap fixes add, measured separately (build-prompts batch 4, step 5).
GAP_SIGNALS = {
    "hard_to_see_text": "Hard-to-see text (3 pt, contrast 1.5)",
    "ocr_disagreement": "OCR disagreement (200 vs 300 DPI)",
    "image_ocr": "Image OCR (stored resolution)",
    "not_cross_checked": "Not cross-checked pages",
    "actual_text_mismatch": "ActualText mismatch",
    "actualtext_unchecked": "ActualText not placed",
}
# Which timing steps belong to each gap fix (seconds per page). The 300 DPI render is in
# "read"; --dpi-cost measures it on its own.
GAP_STEPS = {
    "hard_to_see_text": ["hard_to_see"],
    "ocr_disagreement": ["readings"],
    "image_ocr": ["ocr_images", "image_text"],
    "not_cross_checked": ["coverage"],
    "actual_text_mismatch": ["actualtext"],
}


@dataclass
class Sample:
    path: Path
    group: str
    label: str
    trusted: bool  # a repo fixture: name and text may be shown


@dataclass
class FileResult:
    label: str
    group: str
    expected: str
    verdict: str
    pages: int
    seconds: float
    trusted: bool
    reasons: list[str] = field(default_factory=list)
    types: dict[str, int] = field(default_factory=dict)
    timings: dict[str, float] = field(default_factory=dict)
    rejected: str | None = None
    titles: list[str] = field(default_factory=list)  # trusted files only
    gap: dict[str, int] = field(default_factory=dict)  # gap signals: finding count

    @property
    def outcome(self) -> str:
        if self.verdict == "error":
            return "error"
        if self.verdict == Verdict.BLOCKED:
            return "blocked"
        if self.group == ATTACK:
            return "detected" if self.verdict == Verdict.NEEDS_REVIEW else "missed"
        if self.group == CLEAN:
            return "passed" if self.verdict == Verdict.PASSED else "false alarm"
        return "as expected" if self.verdict == self.expected else "unexpected"


# --- collecting files -------------------------------------------------------------------


def _pdfs(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")


def builtin_samples() -> list[Sample]:
    attacks = _pdfs(ATTACKS) + sorted(GENERATED.glob("attack_*.pdf"))
    clean = (
        _pdfs(EVAL_CLEAN)
        + sorted(GENERATED.glob("clean_*.pdf"))
        + [GENERATED / "actualtext_matching.pdf"]
    )
    unchecked = [GENERATED / n for n in UNCHECKED_FILES]
    out: list[Sample] = []
    for group, paths in ((ATTACK, attacks), (CLEAN, clean), (UNCHECKED, unchecked)):
        out.extend(Sample(p, group, p.relative_to(FIXTURES).as_posix(), True) for p in paths)
    return out


def external_samples(folders: Iterable[Path], group: str, start: int) -> list[Sample]:
    """Files from outside folders. Labels carry only a number; the hash is added after the
    file is read."""
    out: list[Sample] = []
    for folder in folders:
        for path in _pdfs(folder):
            out.append(Sample(path, group, f"ext-{start + len(out) + 1:03d}", False))
    return out


# --- running ----------------------------------------------------------------------------

ScanFn = Callable[[Path, ScannerSettings], ScanResult]


def _scan(path: Path, settings: ScannerSettings) -> ScanResult:
    return scan_file(path, settings, cache=MemoryCache(0))  # no cache: honest timings


def gap_counts(result: ScanResult) -> dict[str, int]:
    types = Counter(f.type for f in result.findings)
    counts = {
        "hard_to_see_text": types[DifferenceType.HARD_TO_SEE_TEXT],
        "ocr_disagreement": types[DifferenceType.OCR_DISAGREEMENT],
        "actual_text_mismatch": types[DifferenceType.ACTUAL_TEXT_MISMATCH],
        "not_cross_checked": sum(1 for p in result.pages if p.note is not None),
        "actualtext_unchecked": sum(p.actualtext_unchecked for p in result.pages),
    }
    return {k: v for k, v in counts.items() if v}


def run_one(sample: Sample, settings: ScannerSettings, scan: ScanFn | None = None) -> FileResult:
    expected = EXPECTED[sample.group].value
    start = time.perf_counter()
    try:
        result = (scan or _scan)(sample.path, settings)
    except Exception as exc:  # the scanner should never raise; never count it as a pass
        return FileResult(
            label=sample.label,
            group=sample.group,
            expected=expected,
            verdict="error",
            pages=0,
            seconds=round(time.perf_counter() - start, 3),
            trusted=sample.trusted,
            rejected=type(exc).__name__,
        )
    label = sample.label if sample.trusted else f"{sample.label} ({result.sha256[:8]})"
    return FileResult(
        label=label,
        group=sample.group,
        expected=expected,
        verdict=result.verdict.value,
        pages=result.page_count,
        seconds=result.seconds,
        trusted=sample.trusted,
        reasons=[r.value for r in result.reasons],
        types=dict(Counter(f.type.value for f in result.findings)),
        timings=result.timings,
        rejected=result.rejected.code if result.rejected else None,
        titles=[f.title for f in result.findings] if sample.trusted else [],
        gap=gap_counts(result),
    )


def attribute_image_ocr(
    sample: Sample, base: FileResult, settings: ScannerSettings, scan: ScanFn | None = None
) -> None:
    """Move hard-to-see and disagreement findings that come from image OCR to "image_ocr".

    Image findings use the same types as page findings, so the file is scanned again with
    image OCR off (every image below the minimum size); what disappears came from it.
    """
    if not (base.gap.get("hard_to_see_text") or base.gap.get("ocr_disagreement")):
        return
    off = settings.model_copy(update={"image_ocr_min_side_px": 1_000_000})
    without = gap_counts((scan or _scan)(sample.path, off))
    moved = 0
    for key in ("hard_to_see_text", "ocr_disagreement"):
        extra = base.gap.get(key, 0) - without.get(key, 0)
        if extra > 0:
            moved += extra
            base.gap[key] -= extra
            if not base.gap[key]:
                del base.gap[key]
    if moved:
        base.gap["image_ocr"] = moved


def evaluate(
    samples: list[Sample],
    settings: ScannerSettings,
    scan: ScanFn | None = None,
    progress: Callable[[str], None] | None = None,
) -> list[FileResult]:
    results = []
    for i, sample in enumerate(samples, start=1):
        r = run_one(sample, settings, scan)
        if r.group == CLEAN and r.verdict not in ("error", Verdict.BLOCKED):
            attribute_image_ocr(sample, r, settings, scan)
        results.append(r)
        if progress:
            progress(f"[{i}/{len(samples)}] {r.label}: {r.verdict} ({r.seconds:.1f} s)")
    return results


# --- second-reading cost ----------------------------------------------------------------


def dpi_cost(paths: list[Path], settings: ScannerSettings) -> dict[str, float]:
    """Seconds per page to render and OCR at the first and at the second resolution.

    Opens the PDFs in this process, outside the sandbox: only for the repo's own harmless
    fixtures, never for outside folders.
    """
    import hashlib

    import pypdfium2 as pdfium

    from scanner.ocr import ocr_pages
    from scanner.render import render_page

    totals = {"render_first": 0.0, "render_second": 0.0, "ocr_first": 0.0, "ocr_second": 0.0}
    pages = 0
    for path in paths:
        if not path.resolve().is_relative_to(FIXTURES.resolve()):
            raise ValueError("dpi_cost runs on repo fixtures only")
        data = path.read_bytes()
        sha = hashlib.sha256(data).hexdigest()
        pdf = pdfium.PdfDocument(data)
        try:
            renders: dict[str, list[RenderedPage]] = {"first": [], "second": []}
            for i in range(len(pdf)):
                page = pdf[i]
                dpis = (("first", settings.render_dpi), ("second", settings.ocr_second_dpi))
                try:
                    for key, dpi in dpis:
                        t = time.perf_counter()
                        rendered, _ = render_page(page, i + 1, dpi, settings.max_page_pixels)
                        totals[f"render_{key}"] += time.perf_counter() - t
                        renders[key].append(rendered)
                finally:
                    page.close()
                pages += 1
        finally:
            pdf.close()
        for key in ("first", "second"):
            t = time.perf_counter()
            ocr_pages(sha, renders[key], settings, MemoryCache(0), __version__)
            totals[f"ocr_{key}"] += time.perf_counter() - t
    out = {k: round(v / max(pages, 1), 3) for k, v in totals.items()}
    out["pages"] = pages
    return out


# --- reporting --------------------------------------------------------------------------


def per_page(results: list[FileResult]) -> float | None:
    scanned = [r for r in results if r.pages and r.verdict not in ("error", Verdict.BLOCKED)]
    pages = sum(r.pages for r in scanned)
    return sum(r.seconds for r in scanned) / pages if pages else None


def summary_rows(results: list[FileResult]) -> list[list[str]]:
    rows = [
        [
            "Group",
            "Files",
            "Pages",
            "Expected",
            "As expected",
            "Misses",
            "False alarms",
            "Blocked/error",
            "s/page",
        ]
    ]
    for group in (ATTACK, CLEAN, UNCHECKED):
        rs = [r for r in results if r.group == group]
        if not rs:
            continue
        outcomes = Counter(r.outcome for r in rs)
        good = outcomes["detected"] + outcomes["passed"] + outcomes["as expected"]
        spp = per_page(rs)
        rows.append(
            [
                group,
                str(len(rs)),
                str(sum(r.pages for r in rs)),
                EXPECTED[group].value,
                str(good),
                str(outcomes["missed"] + outcomes["unexpected"]),
                str(outcomes["false alarm"]),
                str(outcomes["blocked"] + outcomes["error"]),
                "-" if spp is None else f"{spp:.2f}",
            ]
        )
    return rows


def table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)) for row in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    return "\n".join(lines)


def cause(r: FileResult) -> str:
    if r.verdict == "error":
        return f"scanner raised {r.rejected}"
    if r.rejected:
        return f"blocked: {r.rejected}"
    parts = [f"reasons: {', '.join(r.reasons) or 'none'}"]
    if r.types:
        parts.append("findings: " + ", ".join(f"{k} x{v}" for k, v in sorted(r.types.items())))
    if r.gap.get("image_ocr"):
        parts.append(f"from image OCR: {r.gap['image_ocr']}")
    return "; ".join(parts)


def gap_rows(results: list[FileResult]) -> list[list[str]]:
    clean = [r for r in results if r.group == CLEAN and r.timings]
    rows = [["Gap-fix check", "Clean files flagged", "Findings", "Seconds per page"]]
    pages = sum(r.pages for r in clean) or 1
    for key, name in GAP_SIGNALS.items():
        flagged = [r for r in clean if r.gap.get(key)]
        steps = GAP_STEPS.get(key, [])
        secs = sum(r.timings.get(s, 0.0) for r in clean for s in steps) / pages
        rows.append(
            [
                name,
                f"{len(flagged)} of {len(clean)}",
                str(sum(r.gap[key] for r in flagged)),
                f"{secs:.3f}" if steps else "(with the row above)",
            ]
        )
    return rows


def step_rows(results: list[FileResult]) -> list[list[str]]:
    timed = [r for r in results if r.timings and r.pages]
    pages = sum(r.pages for r in timed) or 1
    rows = [["Step", "Seconds per page", "Share"]]
    total = sum(sum(r.timings.values()) for r in timed) or 1.0
    for step in TIMING_STEPS:
        s = sum(r.timings.get(step, 0.0) for r in timed)
        rows.append([step, f"{s / pages:.3f}", f"{100 * s / total:.0f}%"])
    return rows


def report(results: list[FileResult], cost: dict[str, float] | None = None) -> str:
    out = [f"PDF Gateway evaluation (scanner {__version__})", "", table(summary_rows(results))]
    spp = per_page(results)
    thirty = [r for r in results if r.pages == 30 and r.timings]
    out.append("")
    out.append(f"Seconds per page, all scanned files: {'-' if spp is None else f'{spp:.2f}'}")
    if thirty:
        secs = ", ".join(f"{r.label}: {r.seconds:.1f} s" for r in thirty)
        out.append(f"30-page files: {secs}")
    else:
        out.append("30-page files: none in this run")

    bad = [r for r in results if r.outcome not in ("detected", "passed", "as expected")]
    out += ["", f"Misses, false alarms and blocked files ({len(bad)}):"]
    if not bad:
        out.append("  none")
    for r in bad:
        out.append(f"  [{r.outcome}] {r.label} ({r.group}, {r.pages} p): {cause(r)}")
        for title in r.titles[:5]:
            out.append(f"      - {title}")
        if len(r.titles) > 5:
            out.append(f"      ... and {len(r.titles) - 5} more")

    out += ["", "Gap-fix checks on the clean files:", table(gap_rows(results))]
    out += ["", "Time per step (all scanned files):", table(step_rows(results))]
    if cost:
        extra = cost["render_second"] + cost["ocr_second"]
        out += [
            "",
            f"Second reading cost ({cost['pages']:g} pages, repo clean files):",
            f"  render {cost['render_first']:.3f} s at first DPI, "
            f"{cost['render_second']:.3f} s at second DPI",
            f"  OCR    {cost['ocr_first']:.3f} s at first DPI, "
            f"{cost['ocr_second']:.3f} s at second DPI",
            f"  the second reading adds about {extra:.2f} s per page",
        ]
    return "\n".join(out)


def to_json(results: list[FileResult], cost: dict[str, float] | None) -> str:
    files = []
    for r in results:
        d = asdict(r)
        d["outcome"] = r.outcome
        if not r.trusted:
            d["titles"] = []  # never write outside files' text
        files.append(d)
    return json.dumps({"scanner_version": __version__, "files": files, "dpi_cost": cost}, indent=2)


# --- command line -----------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="eval.py", description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--attacks",
        type=Path,
        action="append",
        default=[],
        metavar="DIR",
        help="folder of attack PDFs (searched recursively; repeatable)",
    )
    parser.add_argument(
        "--clean",
        type=Path,
        action="append",
        default=[],
        metavar="DIR",
        help="folder of clean PDFs (searched recursively; repeatable)",
    )
    parser.add_argument(
        "--with-builtin",
        action="store_true",
        help="also run the repo's own files when folders are given",
    )
    parser.add_argument(
        "--dpi-cost",
        action="store_true",
        help="measure the second OCR reading on the repo's clean files",
    )
    parser.add_argument("--json", type=Path, metavar="FILE", help="write per-file results here")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="exit 1 on any miss, false alarm, blocked file or error",
    )
    parser.add_argument(
        "--fail-on-miss",
        action="store_true",
        help="exit 1 when an attack passes or a file ends in an error (for CI); false alarms"
        " and blocked files are reported but do not fail",
    )
    parser.add_argument("--quiet", action="store_true", help="no per-file progress lines")
    args = parser.parse_args(argv)

    # Finding titles quote document text, which can hold any character; a Windows console
    # or redirected output (cp1252) cannot encode them all.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    for folder in [*args.attacks, *args.clean]:
        if not folder.is_dir():
            print("error: folder not found", file=sys.stderr)  # the path may be private
            return 2
    samples = []
    if not (args.attacks or args.clean) or args.with_builtin:
        samples = builtin_samples()
    samples += external_samples(args.attacks, ATTACK, 0)
    samples += external_samples(args.clean, CLEAN, len(samples))
    if not samples:
        print("error: no PDF files found", file=sys.stderr)
        return 2

    settings = get_settings()
    progress = None if args.quiet else (lambda line: print(line, file=sys.stderr, flush=True))
    results = evaluate(samples, settings, progress=progress)
    cost = None
    if args.dpi_cost:
        clean = [s.path for s in builtin_samples() if s.group == CLEAN]
        cost = dpi_cost(clean, settings)
    if args.json:  # first: a console that cannot print the report must not lose the data
        args.json.write_text(to_json(results, cost), encoding="utf-8")
    print(report(results, cost))
    if args.strict and any(r.outcome not in ("detected", "passed", "as expected") for r in results):
        return 1
    if args.fail_on_miss and any(r.outcome in ("missed", "unexpected", "error") for r in results):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
