"""The committed clean evaluation set matches its generator and covers every layout."""

from __future__ import annotations

import pypdfium2 as pdfium

from tests.make_eval_set import EVAL_BUILDERS, EVAL_CLEAN


def test_eval_files_are_current() -> None:
    on_disk = {p.name for p in EVAL_CLEAN.glob("*.pdf")}
    assert on_disk == set(EVAL_BUILDERS), "run `uv run python -m tests.make_eval_set`"
    for name, build in EVAL_BUILDERS.items():
        assert (EVAL_CLEAN / name).read_bytes() == build(), (
            f"{name} is stale: run `uv run python -m tests.make_eval_set`"
        )


def test_eval_set_size_and_layouts() -> None:
    assert len(EVAL_BUILDERS) >= 25
    for kind in ("single_column", "two_columns", "table", "footnotes", "background", "scanned"):
        assert any(name.startswith(kind) for name in EVAL_BUILDERS), kind


def test_page_counts() -> None:
    counts = {}
    for name in EVAL_BUILDERS:
        pdf = pdfium.PdfDocument(EVAL_CLEAN / name)
        try:
            counts[name] = len(pdf)
        finally:
            pdf.close()
    assert sorted(n for n, c in counts.items() if c == 10) == [
        "report_10_pages.pdf",
        "scanned_ocr_layer_10p.pdf",
        "two_columns_10_pages.pdf",
    ]
    assert sorted(n for n, c in counts.items() if c == 30) == [
        "mixed_30_pages.pdf",
        "report_30_pages.pdf",
    ]


def test_scanned_pages_carry_an_invisible_ocr_layer() -> None:
    pdf = pdfium.PdfDocument(EVAL_CLEAN / "scanned_ocr_layer_1p.pdf")
    try:
        text = pdf[0].get_textpage().get_text_range()
    finally:
        pdf.close()
    assert "Club minutes, part 1" in text  # the file text exists, so the page is cross-checked
