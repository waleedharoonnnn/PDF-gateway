"""Command line: ``python -m scanner inspect <file> [--json] [--save-pages DIR]``.

Prints both extractions and the static check signals for every page.

Exit codes: 0 read, 2 rejected (reason printed), 1 unexpected error.
Output goes to the terminal of the person running it; nothing is logged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scanner.errors import IntakeError
from scanner.models import InspectResult, PageResult
from scanner.pipeline import inspect_file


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scanner")
    sub = parser.add_subparsers(dest="command", required=True)
    ins = sub.add_parser("inspect", help="extract text with both extractors and render every page")
    ins.add_argument("file", type=Path)
    ins.add_argument("--json", action="store_true", help="print JSON (page images excluded)")
    ins.add_argument("--save-pages", type=Path, metavar="DIR", help="write page PNGs here")
    args = parser.parse_args(argv)

    if not args.file.is_file():
        print("error: file not found", file=sys.stderr)
        return 2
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
