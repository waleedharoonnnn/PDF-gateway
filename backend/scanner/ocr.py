"""OCR of rendered pages with Tesseract.

Tesseract is called directly (not through pytesseract) so the page image goes in on
stdin and the result comes back on stdout: no page image or text is written to disk.
Each page is its own Tesseract process with a time limit, limited to one thread so
parallel pages do not compete for cores. A page that reads with low confidence is tried
again turned 180, 90 and 270 degrees (upside-down or sideways pages), and the best
reading is kept, with its boxes turned back to the page. Any failure raises ``OcrError``, which the
scan turns into BLOCKED: OCR is the independent check, a scan without it cannot pass.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from functools import lru_cache
from pathlib import Path

from PIL import Image

from scanner.cache import OcrCache, cache_key
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.models import BBox, OcrWord, PageOcr, RenderedPage

WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class OcrError(Exception):
    """OCR could not run or finish. Carries a fixed message, never document content."""

    def __init__(self, code: RejectCode, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


def find_tesseract(settings: ScannerSettings) -> str:
    if settings.tesseract_cmd:
        if Path(settings.tesseract_cmd).is_file():
            return settings.tesseract_cmd
        raise OcrError(RejectCode.OCR_UNAVAILABLE, "The configured OCR program was not found.")
    found = shutil.which("tesseract")
    if found:
        return found
    if sys.platform == "win32" and WINDOWS_DEFAULT.is_file():
        return str(WINDOWS_DEFAULT)
    raise OcrError(RejectCode.OCR_UNAVAILABLE, "The OCR program (Tesseract) is not installed.")


def _env() -> dict[str, str]:
    env = dict(os.environ)
    env["OMP_THREAD_LIMIT"] = "1"
    return env


@lru_cache(maxsize=8)
def tesseract_version(cmd: str) -> str:
    try:
        out = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            [cmd, "--version"],
            capture_output=True,
            timeout=20,
            env=_env(),
            creationflags=_NO_WINDOW,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise OcrError(
            RejectCode.OCR_UNAVAILABLE, "The OCR program could not be started."
        ) from None
    text = (out.stdout or out.stderr).decode("utf-8", errors="replace").strip()
    first = text.splitlines()[0] if text else "tesseract unknown"
    return first[:80]


def engine_id(cmd: str, settings: ScannerSettings) -> str:
    return (
        f"{tesseract_version(cmd)} lang={settings.ocr_lang} psm={settings.ocr_psm} oem=1 "
        f"turns=1 min_conf={settings.ocr_min_page_conf:g}"
    )


# Turns tried when a page reads badly: the page may be upside down or sideways, as
# scanned pages often are. PIL's ROTATE_90 turns the image counter-clockwise.
TURNS = (Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_270)
Turn = tuple[Image.Transpose, int, int]  # turn applied, original width and height in pixels


def _unturn(x: float, y: float, turn: Turn | None) -> tuple[float, float]:
    """A point in the turned image back to the original image."""
    if turn is None:
        return x, y
    t, w, h = turn
    if t == Image.Transpose.ROTATE_180:
        return w - x, h - y
    if t == Image.Transpose.ROTATE_90:
        return w - y, x
    return y, h - x  # ROTATE_270


def parse_tsv(tsv: str, page: int, dpi: int, engine: str, turn: Turn | None = None) -> PageOcr:
    """Word rows (level 5) of Tesseract TSV output, boxes converted from pixels to points."""
    scale = 72 / dpi
    words: list[OcrWord] = []
    lines: dict[tuple[int, int, int], int] = {}
    rows = tsv.splitlines()
    for row in rows[1:]:
        cols = row.split("\t")
        if len(cols) < 12 or cols[0] != "5":
            continue
        text = cols[11].strip()
        try:
            conf = float(cols[10])
            left, top, width, height = (int(c) for c in cols[6:10])
            key = (int(cols[2]), int(cols[3]), int(cols[4]))
        except ValueError:
            continue
        if not text or conf < 0:
            continue
        ax, ay = _unturn(left, top, turn)
        bx, by = _unturn(left + width, top + height, turn)
        line = lines.setdefault(key, len(lines))
        words.append(
            OcrWord(
                text=text,
                bbox=BBox(
                    x0=min(ax, bx) * scale,
                    y0=min(ay, by) * scale,
                    x1=max(ax, bx) * scale,
                    y1=max(ay, by) * scale,
                ),
                conf=max(0.0, min(100.0, conf)),
                line=line,
            )
        )
    return PageOcr(page=page, words=words, engine=engine)


def _tesseract(cmd: str, png: bytes, page: int, dpi: int, settings: ScannerSettings) -> str:
    args = [
        cmd,
        "stdin",
        "stdout",
        "--oem",
        "1",
        "--psm",
        str(settings.ocr_psm),
        "--dpi",
        str(dpi),
        "-l",
        settings.ocr_lang,
        "tsv",
    ]
    try:
        done = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            args,
            input=png,
            capture_output=True,
            timeout=settings.ocr_timeout_s,
            env=_env(),
            creationflags=_NO_WINDOW,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise OcrError(RejectCode.OCR_TIMEOUT, f"Reading page {page} took too long.") from None
    except OSError:
        raise OcrError(
            RejectCode.OCR_UNAVAILABLE, "The OCR program could not be started."
        ) from None
    if done.returncode != 0:
        raise OcrError(RejectCode.OCR_FAILED, f"Page {page} could not be read by OCR.")
    return done.stdout.decode("utf-8", errors="replace")


def _score(ocr: PageOcr) -> float:
    """Total confidence of the words read with reasonable confidence."""
    return sum(w.conf for w in ocr.words if w.conf >= 50)


def _good(ocr: PageOcr, settings: ScannerSettings) -> bool:
    conf = ocr.mean_conf
    return conf is None or conf >= settings.ocr_min_page_conf


def ocr_page(cmd: str, render: RenderedPage, settings: ScannerSettings, engine: str) -> PageOcr:
    """OCR one page. When it reads badly, try the page turned and keep the best reading."""
    tsv = _tesseract(cmd, render.png, render.page, render.dpi, settings)
    best = parse_tsv(tsv, render.page, render.dpi, engine)
    if _good(best, settings):
        return best
    with Image.open(io.BytesIO(render.png)) as image:
        image.load()
        size = image.size
        for t in TURNS:
            buf = io.BytesIO()
            image.transpose(t).save(buf, format="PNG")
            tsv = _tesseract(cmd, buf.getvalue(), render.page, render.dpi, settings)
            candidate = parse_tsv(tsv, render.page, render.dpi, engine, (t, *size))
            if _score(candidate) > _score(best):
                best = candidate
            if _good(best, settings):
                break
    return best


def ocr_pages(
    sha256: str,
    renders: list[RenderedPage],
    settings: ScannerSettings,
    cache: OcrCache | None,
    scanner_version: str,
    on_page: Callable[[int, int], None] | None = None,
) -> list[PageOcr]:
    """OCR every page, never skipping one. Pages run in parallel; results keep page order."""
    cmd = find_tesseract(settings)
    engine = engine_id(cmd, settings)
    total = len(renders)
    results: dict[int, PageOcr] = {}
    todo: list[RenderedPage] = []
    for r in renders:
        key = cache_key(sha256, r.page, scanner_version, r.dpi, engine)
        hit = cache.get(key) if cache is not None else None
        if hit is not None:
            results[r.page] = hit
        else:
            todo.append(r)

    def report() -> None:
        if on_page:
            on_page(len(results), total)

    report()
    if todo:
        with ThreadPoolExecutor(max_workers=settings.effective_ocr_workers) as pool:
            futures: dict[Future[PageOcr], RenderedPage] = {
                pool.submit(ocr_page, cmd, r, settings, engine): r for r in todo
            }
            pending = set(futures)
            while pending:
                done, pending = wait(pending, return_when=FIRST_EXCEPTION)
                for f in done:
                    exc = f.exception()
                    if exc is not None:
                        for p in pending:
                            p.cancel()
                        if isinstance(exc, OcrError):
                            raise exc
                        raise OcrError(RejectCode.OCR_FAILED, "OCR failed.") from None
                    page_ocr = f.result()
                    results[page_ocr.page] = page_ocr
                    if cache is not None:
                        r = futures[f]
                        cache.put(
                            cache_key(sha256, r.page, scanner_version, r.dpi, engine), page_ocr
                        )
                    report()
    if len(results) != total:  # fail closed: every page must have been read
        raise OcrError(RejectCode.OCR_FAILED, "Not every page was read by OCR.")
    return [results[r.page] for r in renders]
