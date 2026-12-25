"""Generate the harmless clean PDFs for evaluation into tests/fixtures/eval/clean/.

Run from backend/:  uv run python -m tests.make_eval_set
Output is deterministic (fixed seeds, standard PDF fonts, Pillow's bundled font for
scanned-style images); tests/test_eval_set.py checks the committed files are current.

Every file is an ordinary document with no trick in it, so the expected verdict is
PASSED. Anything else ``eval.py`` reports for them is a false alarm. The layouts cover
what real documents do that might confuse the comparison: columns, tables, small print,
colored backgrounds, scans with an OCR layer, watermarks, logos and long files.
"""

from __future__ import annotations

import random
import textwrap
from collections.abc import Callable
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from tests.pdfgen import A4, Page, build_pdf, esc, pil_image_xobject

EVAL_CLEAN = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "eval" / "clean"

LETTER = (612.0, 792.0)
LANDSCAPE = (A4[1], A4[0])
FONTS = {
    "F1": "Helvetica",
    "F2": "Helvetica-Bold",
    "F3": "Times-Roman",
    "F4": "Courier",
    "F5": "Times-Italic",
}

# --- harmless sentences -----------------------------------------------------------------

SUBJECTS = [
    "The committee",
    "Our team",
    "The garden club",
    "The library",
    "The bakery",
    "The project group",
    "The school office",
    "The travel desk",
    "The repair crew",
    "The music society",
    "The volunteers",
    "The front desk",
]
VERBS = [
    "reviewed",
    "planned",
    "updated",
    "approved",
    "scheduled",
    "checked",
    "prepared",
    "shared",
    "moved",
    "finished",
    "discussed",
    "printed",
]
OBJECTS = [
    "the spring timetable",
    "the new shelving plan",
    "the monthly newsletter",
    "the volunteer rota",
    "the paint samples",
    "the delivery route",
    "the picnic menu",
    "the training notes",
    "the room booking list",
    "the supply order",
    "the seating chart",
    "the cleaning schedule",
]
MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def _tail(rng: random.Random) -> str:
    choice = rng.randrange(8)
    if choice == 0:
        return f"on {rng.randint(1, 28)} {rng.choice(MONTHS)} 2026."
    if choice == 1:
        return f"before the end of {rng.choice(MONTHS)}."
    if choice == 2:
        return f"with {rng.randint(3, 40)} members present."
    if choice == 3:
        return f"for a total of {rng.randint(10, 990)}.{rng.randint(0, 99):02d} EUR."
    return rng.choice(
        [
            "after a short discussion.",
            "and sent a copy to everyone.",
            "without any changes.",
            "at the usual meeting point.",
        ]
    )


def sentence(rng: random.Random) -> str:
    return f"{rng.choice(SUBJECTS)} {rng.choice(VERBS)} {rng.choice(OBJECTS)} {_tail(rng)}"


def paragraph(rng: random.Random, sentences: int) -> str:
    return " ".join(sentence(rng) for _ in range(sentences))


# --- drawing helpers --------------------------------------------------------------------

# Helvetica widths (per 1 pt of font size) for right-aligning numbers; letters are estimated.
_NARROW = {".": 0.278, ",": 0.278, " ": 0.278, "-": 0.333}


def width(text: str, size: float) -> float:
    return sum(_NARROW.get(c, 0.556) for c in text) * size


def text_at(x: float, y: float, text: str, size: float = 11, font: str = "F1") -> str:
    return f"BT /{font} {size:g} Tf {x:.2f} {y:.2f} Td ({esc(text)}) Tj ET"


def wrap_lines(text: str, col_width: float, size: float) -> list[str]:
    # Conservative: about 0.55 em per character, so lines never run into the next column.
    return textwrap.wrap(text, max(10, int(col_width / (size * 0.55))))


class Writer:
    """Flows paragraphs down one or more columns of a page."""

    def __init__(
        self,
        top: float,
        bottom: float = 72,
        columns: list[tuple[float, float]] | None = None,
        size: float = 11,
        font: str = "F1",
    ) -> None:
        self.ops: list[str] = []
        self.top, self.bottom = top, bottom
        self.columns = columns or [(72, A4[0] - 144)]
        self.col = 0
        self.y = top
        self.size, self.font = size, font

    @property
    def full(self) -> bool:
        return self.col >= len(self.columns)

    def _next_line(self, leading: float) -> bool:
        if self.y - leading < self.bottom:
            self.col += 1
            self.y = self.top
            if self.full:
                return False
        self.y -= leading
        return True

    def heading(self, text: str, size: float = 14) -> None:
        if self._next_line(size * 1.8):
            x, _ = self.columns[self.col]
            self.ops.append(text_at(x, self.y, text, size, "F2"))

    def para(self, text: str) -> None:
        if self.full:
            return
        x, w = self.columns[self.col]
        for line in wrap_lines(text, w, self.size):
            if not self._next_line(self.size * 1.35):
                return
            x, _ = self.columns[self.col]
            self.ops.append(text_at(x, self.y, line, self.size, self.font))
        self.y -= self.size * 0.6

    def fill(self, rng: random.Random, sentences: int = 4) -> None:
        while not self.full:
            self.para(paragraph(rng, sentences))


def footer(n: int, total: int, size: tuple[float, float] = A4) -> str:
    return text_at(size[0] / 2 - 30, 40, f"Page {n} of {total}", 9)


def page(content: str, size: tuple[float, float] = A4, resources: str = "") -> Page:
    return Page(content=content, size=size, fonts=dict(FONTS), resources=resources)


# --- layouts ----------------------------------------------------------------------------


def single_column(rng: random.Random, title: str, font: str = "F1", size: float = 11) -> str:
    w = Writer(top=780, size=size, font=font)
    w.heading(title, 16)
    w.fill(rng)
    return "\n".join(w.ops)


def two_columns(rng: random.Random, title: str, font: str = "F1", size: float = 10) -> str:
    ops = [text_at(72, 770, title, 16, "F2")]
    w = Writer(top=740, columns=[(72, 210), (313, 210)], size=size, font=font)
    w.fill(rng, 3)
    return "\n".join(ops + w.ops)


def table(
    rng: random.Random,
    title: str,
    header: list[str],
    widths: list[float],
    rows: int,
    size: float = 10,
    shade: bool = False,
) -> str:
    ops = [text_at(72, 770, title, 16, "F2")]
    x0, top, row_h = 72.0, 730.0, size * 2.0
    total_w = sum(widths)
    ops.append("0.5 w")
    for r in range(rows + 1):
        y = top - r * row_h
        if shade and r % 2 == 1:
            ops.append(f"0.92 g {x0:.2f} {y - row_h:.2f} {total_w:.2f} {row_h:.2f} re f 0 g")
        cells = header if r == 0 else _row(rng, len(header))
        x = x0
        for c, (cell, cw) in enumerate(zip(cells, widths, strict=True)):
            font = "F2" if r == 0 else "F1"
            tx = x + 4 if c == 0 or r == 0 else x + cw - 4 - width(cell, size)
            ops.append(text_at(tx, y - row_h + size * 0.6, cell, size, font))
            x += cw
    bottom = top - (rows + 1) * row_h
    for r in range(rows + 2):
        y = top - r * row_h
        ops.append(f"{x0:.2f} {y:.2f} m {x0 + total_w:.2f} {y:.2f} l S")
    x = x0
    for cw in [*widths, 0]:
        ops.append(f"{x:.2f} {top:.2f} m {x:.2f} {bottom:.2f} l S")
        x += cw
    return "\n".join(ops)


ITEMS = [
    "Paper cups",
    "Garden gloves",
    "Notebook",
    "Paint brush",
    "Extension cable",
    "Tea towels",
    "Folding chair",
    "Name badges",
    "Bread rolls",
    "Desk lamp",
    "Rope, 10 m",
    "Coloured pens",
]


def _row(rng: random.Random, cols: int) -> list[str]:
    cells = [rng.choice(ITEMS)]
    for _ in range(cols - 1):
        if rng.random() < 0.5:
            cells.append(str(rng.randint(1, 60)))
        else:
            cells.append(f"{rng.randint(1, 2400):,}.{rng.randint(0, 99):02d}")
    return cells


def invoice(rng: random.Random) -> str:
    body = table(rng, "Invoice 2026-0417", ["Item", "Qty", "Price", "Amount"], [220, 60, 90, 90], 9)
    totals = [
        text_at(352, 470, "Subtotal", 10, "F2"),
        text_at(450, 470, "3,482.15", 10),
        text_at(352, 452, "Tax 20%", 10, "F2"),
        text_at(450, 452, "696.43", 10),
        text_at(352, 434, "Total due", 10, "F2"),
        text_at(450, 434, "4,178.58", 10),
        text_at(72, 380, "Payment is due within 30 days of the invoice date.", 10),
        text_at(72, 364, "Thank you for your order.", 10),
    ]
    return body + "\n" + "\n".join(totals)


def footnotes(rng: random.Random, note_pt: float) -> str:
    w = Writer(top=780, bottom=200)
    w.heading("Annual garden report", 16)
    w.fill(rng)
    notes = ["0.4 w 72 180 m 250 180 l S"]
    y = 168.0
    for n in range(1, 6):
        for line in wrap_lines(f"{n} {paragraph(rng, 1)}", 451, note_pt):
            notes.append(text_at(72, y, line, note_pt))
            y -= note_pt * 1.3
    return "\n".join(w.ops + notes)


def background(rng: random.Random, bg: str, ink: str, title: str) -> str:
    w = Writer(top=780)
    w.heading(title, 16)
    w.fill(rng)
    return f"{bg} 0 0 {A4[0]:g} {A4[1]:g} re f\n{ink}\n" + "\n".join(w.ops)


def callout(rng: random.Random) -> str:
    w = Writer(top=780, bottom=470)
    w.heading("Visitor information", 16)
    w.fill(rng)
    box = [
        "1 0.95 0.6 rg 72 300 451 140 re f 0 g",
        text_at(90, 410, "Please note", 12, "F2"),
    ]
    y = 390.0
    for line in wrap_lines(paragraph(rng, 3), 410, 11):
        box.append(text_at(90, y, line, 11))
        y -= 15
    return "\n".join(w.ops + box)


def header_band(rng: random.Random) -> str:
    band = [
        "0.1 0.25 0.55 rg 0 760 595 82 re f",
        "1 g " + text_at(72, 790, "Community newsletter", 22, "F2") + " 0 g",
    ]
    w = Writer(top=730)
    w.heading("This month", 14)
    w.para(paragraph(rng, 4))
    w.ops.append("0 0.3 0.7 rg")
    w.heading("Coming up", 14)
    w.fill(rng, 3)
    return "\n".join(band + w.ops)


def colored_text(rng: random.Random) -> str:
    ops = [text_at(72, 770, "Status board", 16, "F2")]
    y = 730.0
    colors = ["0.75 0 0 rg", "0 0.45 0 rg", "0 0 0.7 rg", "0.45 0.2 0.6 rg", "0 g"]
    for i in range(24):
        ops.append(colors[i % len(colors)])
        ops.append(text_at(72, y, sentence(rng), 11))
        y -= 24
    return "\n".join([*ops, "0 g"])


def letterhead(rng: random.Random) -> str:
    logo = [
        "0.2 0.5 0.3 rg 72 770 m 102 800 l 132 770 l 102 740 l h f",
        "0.9 0.6 0.1 rg 92 760 20 20 re f 0 g",
        text_at(145, 778, "Riverside Allotments", 18, "F2"),
        text_at(145, 762, "12 Orchard Lane, Greenfield", 9),
    ]
    w = Writer(top=700)
    w.para("Dear members,")
    w.fill(rng)
    return "\n".join(logo + w.ops)


def watermark(rng: random.Random) -> str:
    mark = "0.85 g BT /F2 110 Tf 0.707 0.707 -0.707 0.707 150 250 Tm (DRAFT) Tj ET 0 g"
    w = Writer(top=780)
    w.heading("Meeting notes", 16)
    w.fill(rng)
    return mark + "\n" + "\n".join(w.ops)


def form(rng: random.Random) -> str:
    ops = [text_at(72, 770, "Membership form", 16, "F2"), "0.5 w"]
    fields = [
        ("Name", "Sam Example"),
        ("Street", "4 Willow Road"),
        ("Town", "Greenfield"),
        ("Member since", "3 March 2019"),
        ("Plot number", "27"),
        ("Fee paid", "45.00 EUR"),
        ("Signed", "S. Example"),
    ]
    y = 720.0
    for label, value in fields:
        ops.append(text_at(72, y, f"{label}:", 11, "F2"))
        ops.append(f"180 {y - 3:.2f} m 480 {y - 3:.2f} l S")
        ops.append(text_at(186, y, value, 11, "F4"))
        y -= 36
    ops.append(text_at(72, y - 20, sentence(rng), 10))
    return "\n".join(ops)


def bullets(rng: random.Random) -> str:
    ops = [text_at(72, 770, "Checklist for the open day", 16, "F2")]
    y = 735.0
    for _ in range(22):
        ops.append(f"0 g 80 {y + 3:.2f} m 83 {y + 6:.2f} l 86 {y + 3:.2f} l 83 {y:.2f} l h f")
        ops.append(text_at(96, y, sentence(rng), 11))
        y -= 26
    return "\n".join(ops)


def mixed_fonts(rng: random.Random) -> str:
    ops = [text_at(72, 770, "Style guide", 18, "F2")]
    y = 735.0
    for i in range(10):
        ops.append(text_at(72, y, f"Section {i + 1}", 13, "F2"))
        ops.append(text_at(72, y - 18, sentence(rng), 11, "F3"))
        ops.append(text_at(72, y - 34, sentence(rng), 11, "F5"))
        ops.append(text_at(72, y - 50, f"code: item_{i + 1} = {rng.randint(10, 99)}", 10, "F4"))
        y -= 66
    return "\n".join(ops)


def numbers_dense(rng: random.Random) -> str:
    ops = [text_at(72, 770, "Payment schedule", 16, "F2")]
    y = 740.0
    balance = 12_000.0
    for n in range(1, 31):
        pay = rng.randint(200, 450) + rng.randint(0, 99) / 100
        balance -= pay
        day = f"{rng.randint(1, 28)} {MONTHS[(n - 1) % 12]} 2026"
        ops.append(text_at(72, y, f"{n}.", 10))
        ops.append(text_at(100, y, day, 10))
        amount, rest = f"{pay:,.2f} EUR", f"{balance:,.2f} EUR"
        ops.append(text_at(340 - width(amount, 10), y, amount, 10))
        ops.append(text_at(480 - width(rest, 10), y, rest, 10))
        y -= 21
    return "\n".join(ops)


def hyphenated(rng: random.Random) -> str:
    words = paragraph(rng, 14).split()
    ops = [text_at(72, 770, "Reading notes", 16, "F2")]
    y, line = 740.0, ""
    for word in words:
        if len(line) + len(word) + 1 > 70:
            if len(word) > 7:  # split a long word over the line end, as a typesetter does
                cut = len(word) // 2
                ops.append(text_at(72, y, f"{line} {word[:cut]}-", 11))
                line = word[cut:]
            else:
                ops.append(text_at(72, y, line, 11))
                line = word
            y -= 15
        else:
            line = f"{line} {word}".strip()
    ops.append(text_at(72, y, line, 11))
    return "\n".join(ops)


def photo_with_caption(rng: random.Random) -> tuple[str, Image.Image]:
    img = Image.new("L", (480, 320))
    img.putdata([(x // 3 + y // 2 + (x * y) % 7) % 256 for y in range(320) for x in range(480)])
    draw = ImageDraw.Draw(img)
    draw.ellipse((60, 40, 220, 200), fill=30)
    draw.rectangle((260, 120, 440, 300), fill=200)
    w = Writer(top=430)
    w.para(paragraph(rng, 3))
    content = (
        text_at(72, 770, "Field trip", 16, "F2")
        + "\nq 300 0 0 200 72 520 cm /Im1 Do Q\n"
        + text_at(72, 504, "The lake on a calm morning.", 9, "F5")
        + "\n"
        + "\n".join(w.ops)
    )
    return content, img


# --- scanned-style pages with an invisible OCR layer ------------------------------------

SCAN_DPI = 150


def scan_with_ocr_layer(rng: random.Random, title: str) -> tuple[str, Image.Image]:
    """A full-page picture of the text (like a scanner makes) plus the same words as
    invisible text (render mode 3), as OCR software writes them. This is normal and must
    pass."""
    lines = [title, *wrap_lines(paragraph(rng, 9), 420, 12)]
    k = SCAN_DPI / 72
    img = Image.new("L", (int(A4[0] * k), int(A4[1] * k)), 248)
    draw = ImageDraw.Draw(img)
    layer = ["3 Tr"]
    y = 760.0
    for i, line in enumerate(lines):
        size = 16 if i == 0 else 12
        font = ImageFont.load_default(size=int(size * k))
        baseline = y - size
        # Pillow places the top of the text; capitals rise about 0.8 em above the baseline.
        draw.text((72 * k, (A4[1] - baseline - 0.8 * size) * k), line, fill=25, font=font)
        layer.append(text_at(72, baseline, line, size))
        y -= size * 1.6
    for _ in range(250):  # scanner dust
        x, yy = rng.randrange(img.width), rng.randrange(img.height)
        draw.point((x, yy), fill=rng.randint(120, 200))
    img = img.rotate(0.3, resample=Image.Resampling.BICUBIC, fillcolor=248)
    content = f"q {A4[0]:g} 0 0 {A4[1]:g} 0 0 cm /Im1 Do Q\n" + "\n".join(layer) + "\n0 Tr"
    return content, img


def scanned_pdf(seed: int, pages: int) -> bytes:
    rng = _rng(seed)
    out: list[Page] = []
    objects: dict[str, bytes] = {}
    for n in range(1, pages + 1):
        content, img = scan_with_ocr_layer(rng, f"Club minutes, part {n}")
        objects[f"scan{n}"] = pil_image_xobject(img)
        out.append(page(content, resources=f"/XObject << /Im1 @scan{n} >>"))
    return build_pdf(out, objects)


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311  (repeatable test data, not security)


# --- files ------------------------------------------------------------------------------


def one(build: Callable[[random.Random], str], seed: int, size: tuple[float, float] = A4) -> bytes:
    return build_pdf([page(build(_rng(seed)), size)])


def many(builders: list[Callable[[random.Random], str]], pages: int, seed: int) -> bytes:
    rng = _rng(seed)
    out = [
        page(builders[(n - 1) % len(builders)](rng) + "\n" + footer(n, pages))
        for n in range(1, pages + 1)
    ]
    return build_pdf(out)


def with_image(build: Callable[[random.Random], tuple[str, Image.Image]], seed: int) -> bytes:
    content, img = build(_rng(seed))
    p = page(content, resources="/XObject << /Im1 @img >>")
    return build_pdf([p], {"img": pil_image_xobject(img)})


def _report(rng: random.Random) -> str:
    return single_column(rng, "Quarterly report", "F3")


def _columns(rng: random.Random) -> str:
    return two_columns(rng, "Club bulletin")


def _timesheet(rng: random.Random) -> str:
    header = ["Task", "Mon", "Tue", "Wed", "Thu", "Fri"]
    return table(rng, "Timesheet", header, [150, 60, 60, 60, 60, 60], 16, shade=True)


def _small_print(rng: random.Random) -> str:
    return footnotes(rng, 6)


def _light_bg(rng: random.Random) -> str:
    return background(rng, "0.88 0.93 1 rg", "0 g", "Notice board")


def _landscape(rng: random.Random) -> str:
    w = Writer(top=540, bottom=60, columns=[(72, 330), (440, 330)], size=11)
    w.heading("Event plan", 16)
    w.fill(rng, 3)
    return "\n".join(w.ops)


EVAL_BUILDERS: dict[str, Callable[[], bytes]] = {
    "single_column_letter.pdf": lambda: one(lambda r: single_column(r, "Letter to members"), 1),
    "single_column_times_3p.pdf": lambda: many([_report], 3, 2),
    "two_columns_1p.pdf": lambda: one(_columns, 3),
    "two_columns_times_3p.pdf": lambda: many(
        [lambda r: two_columns(r, "Society journal", "F3")], 3, 4
    ),
    "table_invoice.pdf": lambda: one(invoice, 5),
    "table_timesheet_shaded.pdf": lambda: one(_timesheet, 6),
    "table_dense_8pt.pdf": lambda: one(
        lambda r: table(
            r, "Stock list", ["Item", "Shelf", "Count", "Value"], [200, 70, 70, 100], 30, 8
        ),
        7,
    ),
    "footnotes_6pt.pdf": lambda: one(_small_print, 8),
    "footnotes_4_5pt.pdf": lambda: one(lambda r: footnotes(r, 4.5), 9),
    "background_light_blue.pdf": lambda: one(_light_bg, 10),
    "background_dark_white_text.pdf": lambda: one(
        lambda r: background(r, "0.08 0.12 0.25 rg", "1 g", "Evening programme"), 11
    ),
    "background_yellow_callout.pdf": lambda: one(callout, 12),
    "header_band_colored.pdf": lambda: one(header_band, 13),
    "colored_text.pdf": lambda: one(colored_text, 14),
    "logo_letterhead.pdf": lambda: one(letterhead, 15),
    "watermark_light_draft.pdf": lambda: one(watermark, 16),
    "form_filled.pdf": lambda: one(form, 17),
    "bullet_list.pdf": lambda: one(bullets, 18),
    "mixed_fonts.pdf": lambda: one(mixed_fonts, 19),
    "landscape_two_columns.pdf": lambda: one(_landscape, 20, LANDSCAPE),
    "us_letter.pdf": lambda: one(lambda r: single_column(r, "Trip summary"), 21, LETTER),
    "numbers_dates_dense.pdf": lambda: one(numbers_dense, 22),
    "hyphenated_lines.pdf": lambda: one(hyphenated, 23),
    "photo_with_caption.pdf": lambda: with_image(photo_with_caption, 24),
    "scanned_ocr_layer_1p.pdf": lambda: scanned_pdf(25, 1),
    "scanned_ocr_layer_3p.pdf": lambda: scanned_pdf(26, 3),
    "scanned_ocr_layer_10p.pdf": lambda: scanned_pdf(27, 10),
    "report_10_pages.pdf": lambda: many([_report, _report, _timesheet, _small_print], 10, 28),
    "two_columns_10_pages.pdf": lambda: many([_columns], 10, 29),
    "report_30_pages.pdf": lambda: many([_report], 30, 30),
    "mixed_30_pages.pdf": lambda: many(
        [_report, _columns, _timesheet, _small_print, _light_bg, invoice], 30, 31
    ),
}


def main() -> None:
    EVAL_CLEAN.mkdir(parents=True, exist_ok=True)
    for name, build in EVAL_BUILDERS.items():
        (EVAL_CLEAN / name).write_bytes(build())
        print(f"wrote {name}")


if __name__ == "__main__":
    main()
