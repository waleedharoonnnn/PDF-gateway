"""OCR: TSV parsing, turned pages, failures and timeouts, the parallel runner and cache."""

import threading
import time

import pytest
from PIL import Image

import scanner.ocr as ocr
from scanner.cache import MemoryCache
from scanner.config import ScannerSettings
from scanner.errors import RejectCode
from scanner.models import BBox, PageOcr, RenderedPage
from scanner.ocr import OcrError, find_tesseract, ocr_page, ocr_pages, parse_tsv
from scanner.pipeline import inspect_file
from tests.conftest import GENERATED

HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
)


def _row(
    level: int, block: int, line: int, box: tuple[int, int, int, int], conf: float, text: str
) -> str:
    return "\t".join(map(str, (level, 1, block, 1, line, 1, *box, conf, text)))


def test_parse_tsv() -> None:
    tsv = "\n".join(
        [
            HEADER,
            _row(4, 1, 1, (0, 0, 500, 40), -1, ""),
            _row(5, 1, 1, (200, 100, 100, 40), 96.5, "Invoice"),
            _row(5, 1, 1, (320, 100, 60, 40), 91.0, "due"),
            _row(5, 1, 2, (200, 200, 50, 40), 88.0, "100"),
            _row(5, 1, 2, (260, 200, 50, 40), -1, "skip"),
            _row(5, 1, 2, (260, 200, 50, 40), 50.0, "  "),
        ]
    )
    page = parse_tsv(tsv, 3, 200, "engine")
    assert [w.text for w in page.words] == ["Invoice", "due", "100"]
    assert [w.line for w in page.words] == [0, 0, 1]
    assert page.words[0].bbox == BBox(x0=72, y0=36, x1=108, y1=50.4)
    assert page.page == 3 and page.mean_conf == pytest.approx((96.5 + 91 + 88) / 3)


@pytest.mark.parametrize("turn", ocr.TURNS)
def test_turned_boxes_map_back(turn: Image.Transpose) -> None:
    w, h, x, y = 40, 20, 5, 3
    image = Image.new("L", (w, h), 0)
    image.putpixel((x, y), 255)
    turned = image.transpose(turn)
    tx, ty = next(
        (i % turned.width, i // turned.width) for i, v in enumerate(turned.tobytes()) if v
    )
    tsv = "\n".join([HEADER, _row(5, 1, 1, (tx, ty, 1, 1), 90, "dot")])
    (word,) = parse_tsv(tsv, 1, 72, "e", (turn, w, h)).words
    assert word.bbox == BBox(x0=x, y0=y, x1=x + 1, y1=y + 1)


def test_configured_path_must_exist(settings: ScannerSettings) -> None:
    bad = settings.model_copy(update={"tesseract_cmd": "C:/nowhere/tesseract.exe"})
    with pytest.raises(OcrError) as err:
        find_tesseract(bad)
    assert err.value.code == RejectCode.OCR_UNAVAILABLE


def _render(name: str, settings: ScannerSettings, page: int = 1) -> RenderedPage:
    return inspect_file(GENERATED / name, settings).pages[page - 1].render


@pytest.mark.tesseract
def test_reads_a_clean_page_with_boxes(settings: ScannerSettings) -> None:
    result = inspect_file(GENERATED / "clean_single.pdf", settings).pages[0]
    cmd = find_tesseract(settings)
    page = ocr_page(cmd, result.render, settings, "e")
    assert [w.text for w in page.words[:4]] == ["Page", "1", "of", "1"]
    assert page.mean_conf is not None and page.mean_conf > 90
    pdfium_box = result.extractions[0].words[0].bbox  # type: ignore[index]
    ocr_box = page.words[0].bbox
    assert abs(ocr_box.x0 - pdfium_box.x0) < 3 and abs(ocr_box.y1 - pdfium_box.y1) < 4


@pytest.mark.tesseract
@pytest.mark.parametrize("page", [3, 4])  # /Rotate 180 and 270: shown upside down / sideways
def test_turned_pages_are_read(
    page: int, settings: ScannerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    real = ocr._tesseract

    def counting(*args, **kwargs):  # type: ignore[no-untyped-def]
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ocr, "_tesseract", counting)
    render = _render("clean_rotated_cropped.pdf", settings, page)
    result = ocr_page(find_tesseract(settings), render, settings, "e")
    assert "Rotated" in [w.text for w in result.words]
    assert result.mean_conf is not None and result.mean_conf > 85
    assert len(calls) > 1
    width_pt, height_pt = render.width_px * 72 / render.dpi, render.height_px * 72 / render.dpi
    assert all(0 <= w.bbox.x0 < w.bbox.x1 <= width_pt + 1 for w in result.words)
    assert all(0 <= w.bbox.y0 < w.bbox.y1 <= height_pt + 1 for w in result.words)


@pytest.mark.tesseract
def test_timeout(settings: ScannerSettings) -> None:
    fast = settings.model_copy(update={"ocr_timeout_s": 0.001})
    with pytest.raises(OcrError) as err:
        ocr_page(find_tesseract(settings), _render("clean_single.pdf", settings), fast, "e")
    assert err.value.code == RejectCode.OCR_TIMEOUT


@pytest.mark.tesseract
def test_tesseract_error_is_a_failure(settings: ScannerSettings) -> None:
    bad = settings.model_copy(update={"ocr_lang": "notalanguage"})
    with pytest.raises(OcrError) as err:
        ocr_page(find_tesseract(settings), _render("clean_single.pdf", settings), bad, "e")
    assert err.value.code == RejectCode.OCR_FAILED


# --- the parallel runner, with a fake OCR ---------------------------------------------


def _renders(n: int) -> list[RenderedPage]:
    return [
        RenderedPage(page=p, dpi=200, width_px=10, height_px=10, png=b"") for p in range(1, n + 1)
    ]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    calls: list[int] = []
    active = {"now": 0, "max": 0}
    lock = threading.Lock()

    def fake_page(
        cmd: str, render: RenderedPage, settings: ScannerSettings, engine: str
    ) -> PageOcr:
        with lock:
            calls.append(render.page)
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.05 * (6 - render.page % 6))  # finish out of order
        with lock:
            active["now"] -= 1
        if render.page == 99:
            raise RuntimeError("boom")
        return PageOcr(page=render.page, words=[], engine=engine)

    monkeypatch.setattr(ocr, "find_tesseract", lambda s: "tesseract")
    monkeypatch.setattr(ocr, "engine_id", lambda cmd, s: "fake-engine")
    monkeypatch.setattr(ocr, "ocr_page", fake_page)
    return calls, active


def test_runner_keeps_page_order_and_reports_progress(fake, settings: ScannerSettings) -> None:  # type: ignore[no-untyped-def]
    calls, active = fake
    progress: list[tuple[int, int]] = []
    s = settings.model_copy(update={"ocr_workers": 3})
    result = ocr_pages("h", _renders(7), s, None, "v", on_page=lambda d, t: progress.append((d, t)))
    assert [r.page for r in result] == list(range(1, 8))
    assert sorted(calls) == list(range(1, 8))  # every page, none skipped
    assert progress[0] == (0, 7) and progress[-1] == (7, 7) and len(progress) == 8
    assert 1 < active["max"] <= 3


def test_runner_uses_the_cache(fake, settings: ScannerSettings) -> None:  # type: ignore[no-untyped-def]
    calls, _ = fake
    cache = MemoryCache(10)
    ocr_pages("h", _renders(3), settings, cache, "v")
    assert len(calls) == 3
    ocr_pages("h", _renders(3), settings, cache, "v")
    assert len(calls) == 3  # second run: all from cache
    ocr_pages("other-file", _renders(3), settings, cache, "v")
    assert len(calls) == 6


def test_runner_failure_is_an_ocr_error(fake, settings: ScannerSettings) -> None:  # type: ignore[no-untyped-def]
    renders = [*_renders(2), RenderedPage(page=99, dpi=200, width_px=1, height_px=1, png=b"")]
    with pytest.raises(OcrError) as err:
        ocr_pages("h", renders, settings, None, "v")
    assert err.value.code == RejectCode.OCR_FAILED
    assert "boom" not in err.value.message


def test_default_workers(settings: ScannerSettings) -> None:
    assert 1 <= settings.effective_ocr_workers <= 4
    assert settings.model_copy(update={"ocr_workers": 2}).effective_ocr_workers == 2
