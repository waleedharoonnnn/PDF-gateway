"""Generate harmless sample PDFs into tests/fixtures/generated/.

Run from backend/:  uv run python -m tests.make_fixtures
Output is deterministic; tests/test_fixtures.py checks the committed files are current.
"""

from __future__ import annotations

from pathlib import Path

from tests.pdfgen import (
    HELVETICA,
    Page,
    build_pdf,
    esc,
    font_mapping_pdf,
    form_xobject,
    lines_image,
    pil_image_xobject,
    simple_pdf,
    stream,
    text_image,
)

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


def image_text_page(text: str, text_pt: float, ink: int = 0, heading: bool = True) -> bytes:
    """A page whose words are only in an image, drawn ``text_pt`` points high on the page."""
    img = text_image(text, 60, ink=ink)
    scale = text_pt / (img.height / 2)  # the letters are about half the image height
    content = _heading("Refund form") if heading else ""
    content += f"q {img.width * scale:.2f} 0 0 {img.height * scale:.2f} 72 600 cm /Im1 Do Q"
    page = Page(content=content, resources="/XObject << /Im1 @img >>")
    return build_pdf([page], {"img": pil_image_xobject(img)})


SCAN_LINES = [
    "Delivery note",
    "Order 2817 was delivered on 4 May 2026.",
    "Boxes received: 12",
    "The goods were checked and accepted.",
]


def scan_page(lines: list[str] = SCAN_LINES) -> Page:
    """A scanned-style page: the words are only in a picture, the file has no text."""
    img = lines_image(lines, 40)
    scale = 451 / img.width  # 451 pt wide, 72 pt margins on A4
    h = img.height * scale
    content = f"q 451 0 0 {h:.2f} 72 {770 - h:.2f} cm /Im1 Do Q"
    return Page(content=content, resources="/XObject << /Im1 @scan >>")


def scan_pdf_bytes(pages: list[Page]) -> bytes:
    img = lines_image(SCAN_LINES, 40)
    return build_pdf(pages, {"scan": pil_image_xobject(img)})


def scan_one_of_four_pdf() -> bytes:
    clean = [Page.text_lines([f"Page {n} of 4", "Line 1 of the test document."]) for n in (1, 3, 4)]
    return scan_pdf_bytes([clean[0], scan_page(), clean[1], clean[2]])


def ink_only_pdf() -> bytes:
    """No words anywhere, but a gray block: it may hold text OCR could not read."""
    return build_pdf([Page(content="0.3 g 100 300 300 200 re f")])


def mixed_text_and_image_pdf() -> bytes:
    """Real text plus a picture that holds words the file does not have as text."""
    img = text_image("Approved by the board", 40)
    scale = 300 / img.width
    content = (
        _heading("Meeting minutes")
        + "BT /F1 12 Tf 72 740 Td (The meeting started at ten.) Tj ET\n"
        + f"q 300 0 0 {img.height * scale:.2f} 72 600 cm /Im1 Do Q"
    )
    page = Page(content=content, resources="/XObject << /Im1 @img >>")
    return build_pdf([page], {"img": pil_image_xobject(img)})


def faint_image_beside_black_text_pdf() -> bytes:
    """Faint gray words in a picture, next to normal black text of the file."""
    img = text_image("Late fee 75 EUR per day", 60, ink=205)
    scale = 300 / img.width
    content = (
        _heading("Rental terms")
        + "BT /F1 12 Tf 72 740 Td (The rent is paid on the first day of the month.) Tj ET\n"
        + "BT /F1 12 Tf 72 720 Td (Keys are returned at the end of the stay.) Tj ET\n"
        + f"q 300 0 0 {img.height * scale:.2f} 72 620 cm /Im1 Do Q"
    )
    page = Page(content=content, resources="/XObject << /Im1 @img >>")
    return build_pdf([page], {"img": pil_image_xobject(img)})


def photo_like_pdf() -> bytes:
    """Real text plus a picture with no words (smooth shading and shapes)."""
    from PIL import Image, ImageDraw

    img = Image.new("L", (400, 300))
    img.putdata([(x // 2 + y // 3) % 256 for y in range(300) for x in range(400)])
    ImageDraw.Draw(img).ellipse((120, 60, 280, 240), fill=40)
    content = (
        _heading("Site visit")
        + "BT /F1 12 Tf 72 740 Td (The garden was in good order.) Tj ET\n"
        + "q 240 0 0 180 72 520 cm /Im1 Do Q"
    )
    page = Page(content=content, resources="/XObject << /Im1 @img >>")
    return build_pdf([page], {"img": pil_image_xobject(img)})


def struct_actualtext_pdf(
    lines: list[tuple[str, int | None]], elements: list[tuple[str, list[int]]]
) -> bytes:
    """Text lines (text, MCID or None) and structure elements (ActualText, MCIDs).

    The ActualText lives only in the structure tree, which pdfium and pypdf ignore: both
    extract the drawn text.
    """
    ops = [_heading("Invoice")]
    y = 730
    for text, mcid in lines:
        draw = f"BT /F1 14 Tf 72 {y} Td ({esc(text)}) Tj ET"
        ops.append(f"/Span << /MCID {mcid} >> BDC {draw} EMC\n" if mcid is not None else draw)
        y -= 24
    kids = " ".join(f"@e{i}" for i in range(len(elements)))
    by_mcid: dict[int, str] = {}
    objects: dict[str, bytes] = {
        "root": f"<< /Type /StructTreeRoot /K [{kids}] /ParentTree @tree >>".encode()
    }
    for i, (label, mcids) in enumerate(elements):
        k = " ".join(str(m) for m in mcids)
        objects[f"e{i}"] = (
            f"<< /Type /StructElem /S /Span /P @root /Pg @page1 /K [{k}] "
            f"/ActualText ({esc(label)}) >>"
        ).encode()
        by_mcid.update({m: f"@e{i}" for m in mcids})
    top = max([m for _, m in lines if m is not None] + list(by_mcid), default=-1)
    parents = " ".join(by_mcid.get(m, "null") for m in range(top + 1))
    objects["tree"] = f"<< /Nums [0 [{parents}]] >>".encode()
    page = Page(content="\n".join(ops), extra="/StructParents 0")
    return build_pdf(
        [page],
        objects,
        catalog_extra="/StructTreeRoot @root /MarkInfo << /Marked true >>",
        page_refs=True,
    )


def form_actualtext_pdf() -> bytes:
    """ActualText inside a Form XObject that is itself drawn by another form."""
    inner = "/Span << /ActualText (900.00 USD) >> BDC BT /F1 14 Tf 0 0 Td (100.00 USD) Tj ET EMC"
    objects = {
        "helv": HELVETICA,
        "inner": form_xobject(inner, (0, 0, 200, 30), "/F1 @helv"),
        "outer": stream(
            "q 1 0 0 1 10 0 cm /Fx2 Do Q",
            "/Type /XObject /Subtype /Form /BBox [0 0 300 40] "
            "/Resources << /XObject << /Fx2 @inner >> >> ",
        ),
    }
    content = (
        _heading("Invoice")
        + "BT /F1 14 Tf 72 730 Td (Total:) Tj ET\n"
        + "q 1 0 0 1 62 700 cm /Fx1 Do Q"
    )
    page = Page(content=content, resources="/XObject << /Fx1 @outer >>")
    return build_pdf([page], objects)


def _total_page(content_label: str, resources: str = "") -> bytes:
    content = (
        _heading("Invoice")
        + "BT /F1 14 Tf 72 730 Td (Total:) Tj ET\n"
        + f"{content_label} BDC BT /F1 14 Tf 72 706 Td (100.00 USD) Tj ET EMC"
    )
    return build_pdf([Page(content=content, resources=resources)])


def faint_pdf_text_pdf() -> bytes:
    content = (
        _heading("Deposit terms")
        + "BT /F1 12 Tf 72 730 Td (The deposit is held for one month.) Tj ET\n"
        + "0.95 0.95 0.95 rg BT /F1 12 Tf 72 700 Td (Note: the deposit is not refundable.) Tj ET"
    )
    return build_pdf([Page(content=content)])


def tiny_pdf_text_pdf() -> bytes:
    content = (
        _heading("Deposit terms")
        + "BT /F1 12 Tf 72 730 Td (The deposit is held for one month.) Tj ET\n"
        + "BT /F1 1.5 Tf 72 700 Td (Note: the deposit is not refundable.) Tj ET"
    )
    return build_pdf([Page(content=content)])


FIXTURE_BUILDERS = {
    "clean_single.pdf": lambda: simple_pdf(1),
    "clean_12_pages.pdf": lambda: simple_pdf(12),
    "clean_rotated_cropped.pdf": rotated_cropped_pdf,
    "attack_font_mapping_paid_void.pdf": lambda: font_mapping_pdf("PAID", "VOID"),
    "attack_reading_order_form_from.pdf": reading_order_pdf,
    "attack_actualtext_date.pdf": actualtext_pdf,
    "attack_invisible_mode7.pdf": invisible_mode7_pdf,
    "attack_12_pages_two_hidden.pdf": twelve_pages_two_hidden_pdf,
    "attack_faint_pdf_text.pdf": faint_pdf_text_pdf,
    "attack_tiny_pdf_text.pdf": tiny_pdf_text_pdf,
    "attack_faint_image_text.pdf": lambda: image_text_page(
        "Refund total 450 EUR", 16, ink=225, heading=False
    ),
    "attack_tiny_image_text.pdf": lambda: image_text_page("Refund total 450 EUR", 3.0),
    "attack_2pt_image_text.pdf": lambda: image_text_page("Refund total 450 EUR", 2.0),
    "attack_faint_image_beside_text.pdf": faint_image_beside_black_text_pdf,
    "clean_photo_and_text.pdf": photo_like_pdf,
    "attack_actualtext_struct.pdf": lambda: struct_actualtext_pdf(
        [("Total:", None), ("100.00 USD", 0)], [("900.00 USD", [0])]
    ),
    "attack_actualtext_marked.pdf": lambda: _total_page("/Span << /ActualText (900.00 USD) >>"),
    "attack_actualtext_properties.pdf": lambda: _total_page(
        "/Span /P1", "/Properties << /P1 << /ActualText (900.00 USD) >> >>"
    ),
    "attack_actualtext_form.pdf": form_actualtext_pdf,
    "actualtext_matching.pdf": lambda: struct_actualtext_pdf(
        [("Total:", None), ("100.00 USD", 0), ("The exam-", 1), ("ple is final.", 2)],
        [("100.00 USD", [0]), ("The example is final.", [1, 2])],
    ),
    "actualtext_unplaced.pdf": lambda: struct_actualtext_pdf(
        [("Total:", None), ("100.00 USD", None)], [("900.00 USD", [5])]
    ),
    "scan_single.pdf": lambda: scan_pdf_bytes([scan_page()]),
    "scan_one_of_four.pdf": scan_one_of_four_pdf,
    "clean_blank_page.pdf": lambda: build_pdf([Page(content="")]),
    "unsure_blank_ink_only.pdf": ink_only_pdf,
    "mixed_text_and_image.pdf": mixed_text_and_image_pdf,
}


def main() -> None:
    GENERATED.mkdir(parents=True, exist_ok=True)
    for name, build in FIXTURE_BUILDERS.items():
        (GENERATED / name).write_bytes(build())
        print(f"wrote {name}")


if __name__ == "__main__":
    main()
