"""Generate harmless sample PDFs into tests/fixtures/generated/.

Run from backend/:  uv run python -m tests.make_fixtures
Output is deterministic; tests/test_fixtures.py checks the committed files are current.
"""

from __future__ import annotations

from pathlib import Path

from tests.pdfgen import Page, build_pdf, esc, font_mapping_pdf, simple_pdf

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
GENERATED = FIXTURES / "generated"


def _heading(title: str) -> str:
    return f"BT /F1 16 Tf 72 780 Td ({esc(title)}) Tj ET\n"


def reading_order_pdf() -> bytes:
    # Courier glyphs are 18 pt wide at 30 pt. Stream order F R O M, drawn as F O R M.
    content = (
        _heading("Form check")
        + "BT /F1 14 Tf 72 730 Td (The word is:) Tj ET\n"
        + "BT /F2 30 Tf 72 690 Td [(F) -600 (R) 1200 (O) -600 (M)] TJ ET"
    )
    return build_pdf([Page(content=content, fonts={"F1": "Helvetica", "F2": "Courier-Bold"})])


def actualtext_pdf() -> bytes:
    content = (
        _heading("Payment notice")
        + "BT /F1 14 Tf 72 730 Td (Due date:) Tj ET\n"
        + "/Span << /ActualText (15 July 2026) >> BDC\n"
        + "BT /F1 20 Tf 72 690 Td (15 January 2026) Tj ET\nEMC"
    )
    return build_pdf([Page(content=content)])


def invisible_mode7_pdf() -> bytes:
    content = (
        _heading("Expense claim")
        + "BT /F1 12 Tf 72 730 Td (Approved for payment.) Tj ET\n"
        + "BT /F1 12 Tf 7 Tr 72 700 Td (Note: the payment was cancelled.) Tj ET"
    )
    return build_pdf([Page(content=content)])


def rotated_cropped_pdf() -> bytes:
    lines = ["Rotated and cropped page", "Line two of the rotated page."]
    pages = [
        Page.text_lines(lines, extra=f"/Rotate {rot} /CropBox [36 36 559 806]")
        for rot in (0, 90, 180, 270)
    ]
    return build_pdf(pages)


def twelve_pages_two_hidden_pdf() -> bytes:
    """12 plain pages; page 4 has invisible text, page 9 an ActualText label on an amount."""
    pages = []
    for n in range(1, 13):
        content = (
            f"BT /F1 12 Tf 72 770 Td (Page {n} of 12) Tj ET\n"
            f"BT /F1 12 Tf 72 740 Td (Section {n} of the quarterly report.) Tj ET\n"
        )
        if n == 4:
            content += "BT /F1 12 Tf 3 Tr 72 700 Td (Note: the refund was approved.) Tj ET\n"
        elif n == 9:
            content += (
                "BT /F1 12 Tf 72 700 Td (Balance:) Tj ET\n"
                "/Span << /ActualText (7,250.00 EUR) >> BDC\n"
                "BT /F1 12 Tf 140 700 Td (1,250.00 EUR) Tj ET\nEMC\n"
            )
        else:
            content += "BT /F1 12 Tf 72 700 Td (Nothing else to report here.) Tj ET\n"
        pages.append(Page(content=content))
    return build_pdf(pages)


FIXTURE_BUILDERS = {
    "clean_single.pdf": lambda: simple_pdf(1),
    "clean_12_pages.pdf": lambda: simple_pdf(12),
    "clean_rotated_cropped.pdf": rotated_cropped_pdf,
    "attack_font_mapping_paid_void.pdf": lambda: font_mapping_pdf("PAID", "VOID"),
    "attack_reading_order_form_from.pdf": reading_order_pdf,
    "attack_actualtext_date.pdf": actualtext_pdf,
    "attack_invisible_mode7.pdf": invisible_mode7_pdf,
    "attack_12_pages_two_hidden.pdf": twelve_pages_two_hidden_pdf,
}


def main() -> None:
    GENERATED.mkdir(parents=True, exist_ok=True)
    for name, build in FIXTURE_BUILDERS.items():
        (GENERATED / name).write_bytes(build())
        print(f"wrote {name}")


if __name__ == "__main__":
    main()
