"""Command line.

``python -m scanner inspect <file> [--json] [--save-pages DIR]``: both extractions and the
static check signals for every page. Exit codes: 0 read, 2 rejected, 1 unexpected error.

``python -m scanner scan <file> [--json]``: the full check with a verdict. Exit codes:
0 passed, 3 needs review, 2 blocked, 1 unexpected error.

Output goes to the terminal of the person running it; nothing is logged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scanner.errors import IntakeError
from scanner.models import InspectResult, PageResult, ScanResult, Verdict
from scanner.pipeline import inspect_file
from scanner.scan import scan_file

SCAN_EXIT = {Verdict.PASSED: 0, Verdict.NEEDS_REVIEW: 3, Verdict.BLOCKED: 2}


def _print_text(result: InspectResult) -> None:
    print(
        f"pages: {result.page_count}  size: {result.size_bytes:,} bytes  "
        f"sha256: {result.sha256[:16]}"
    )
    for page in result.pages:
        info, render = page.info, page.render
        print(
            f"\n=== page {page.page}  {info.width_pt:g} x {info.height_pt:g} pt  "
            f"rotation {info.rotation}  rendered {render.width_px} x {render.height_px} px "
            f"@ {render.dpi} dpi"
        )
        for ex in page.extractions:
            words = "no boxes" if ex.words is None else f"{len(ex.words)} words"
            status = f"  FAILED ({ex.error})" if ex.error else ""
            print(f"--- {ex.extractor} ({words}){status}")
            for line in ex.text.splitlines() or ["(no text)"]:
                print(f"    {line}")
        _print_checks(page)


def _print_checks(page: PageResult) -> None:
    found, errors = page.static_findings, page.check_errors
    print(f"--- static checks ({len(found)} signal(s), {len(errors)} error(s))")
    for f in found:
        where = "" if f.box is None else f" at ({f.box.x0:.0f}, {f.box.y0:.0f})"
        details = ", ".join(f"{k}={v}" for k, v in f.evidence.items())
        text = f" {f.text[:60]!r}" if f.text else ""
        print(f"    [{f.severity}] {f.type}{where}{text}  {details}")
    for e in errors:
        print(f"    [error] check {e.check} could not run ({e.error})")


def _save_pages(result: InspectResult, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for page in result.pages:
        (folder / f"page-{page.page:03d}.png").write_bytes(page.render.png)
    print(f"\nSaved {len(result.pages)} page image(s) to {folder}")


def _print_scan(result: ScanResult) -> None:
    label = {"passed": "PASSED", "needs_review": "NEEDS REVIEW", "blocked": "BLOCKED"}
    print(f"{label[result.verdict]}  pages: {result.page_count}  time: {result.seconds:.1f} s")
    if result.rejected is not None:
        print(f"reason: {result.rejected.message} ({result.rejected.code})")
        return
    if result.reasons:
        print("reasons: " + ", ".join(r.value for r in result.reasons))
    affected = sorted({p for f in result.findings for p in f.pages})
    print(f"{len(result.findings)} difference(s) on {len(affected)} of {result.page_count} page(s)")
    for f in result.findings:
        pages = ", ".join(map(str, f.pages))
        print(f"\n[{f.severity}] {f.title}")
        print(f"    {f.explanation}")
        print(f"    type: {f.type}  pages: {pages}  extractors: {', '.join(f.extractors)}")
        if f.signals:
            print(f"    signals: {', '.join(f.signals)}")
    for p in result.pages:
        notes = []
        if p.low_confidence:
            notes.append(f"low OCR confidence ({p.ocr_mean_conf})")
        if p.check_errors:
            notes.append(f"{len(p.check_errors)} check error(s)")
        if p.extractor_errors:
            notes.append("extractor failed: " + ", ".join(p.extractor_errors))
        if p.compare_limit:
            notes.append("too many words to compare")
        if notes:
            print(f"page {p.page}: " + "; ".join(notes))
    print("\n=== safe text (from the rendered pages only)")
    for page in result.safe_text:
        print(f"--- page {page.page}")
        for line in page.text.splitlines() or ["(no text)"]:
            print(f"    {line}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scanner")
    sub = parser.add_subparsers(dest="command", required=True)
    ins = sub.add_parser("inspect", help="extract text with both extractors and render every page")
    ins.add_argument("file", type=Path)
    ins.add_argument("--json", action="store_true", help="print JSON (page images excluded)")
    ins.add_argument("--save-pages", type=Path, metavar="DIR", help="write page PNGs here")
    sc = sub.add_parser("scan", help="compare page and file, give a verdict and safe text")
    sc.add_argument("file", type=Path)
    sc.add_argument("--json", action="store_true", help="print the result as JSON")
    args = parser.parse_args(argv)

    if not args.file.is_file():
        print("error: file not found", file=sys.stderr)
        return 2
    if args.command == "scan":
        scanned = scan_file(args.file)
        if args.json:
            print(scanned.model_dump_json(indent=2))
        else:
            _print_scan(scanned)
        return SCAN_EXIT[scanned.verdict]
    try:
        result = inspect_file(args.file)
    except IntakeError as exc:
        if args.json:
            print(json.dumps({"rejected": exc.code.value, "reason": exc.message}))
        else:
            print(f"REJECTED ({exc.code.value}): {exc.message}", file=sys.stderr)
        return 2

    if args.json:
        print(result.model_dump_json(indent=2))
    else:
        _print_text(result)
    if args.save_pages:
        _save_pages(result, args.save_pages)
    return 0
