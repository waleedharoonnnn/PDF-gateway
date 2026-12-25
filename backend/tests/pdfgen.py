"""Tiny raw PDF writer for harmless test files.

Builds PDFs by hand (no third-party generator) so tests control every byte
and the xref table is always correct.

Extra objects (for example a ToUnicode CMap stream) are passed to
``build_pdf(..., objects={"name": b"..."})`` and referenced anywhere in page
content, page extras or font dictionaries as ``@name``, which becomes
``N 0 R``. With ``page_refs=True`` the pages can be referenced too, as ``@page1``,
``@page2`` and so on (for structure trees); older files keep their object numbers.
"""

from __future__ import annotations

import re
import zlib
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageFont

A4 = (595.0, 842.0)


def esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def stream(data: bytes | str, dict_extra: str = "") -> bytes:
    raw = data.encode("latin-1") if isinstance(data, str) else data
    return f"<< /Length {len(raw)} {dict_extra}>>\nstream\n".encode() + raw + b"\nendstream"


@dataclass
class Page:
    """One page: raw content stream plus page dictionary extras.

    ``fonts`` maps resource names to a standard base font name (``Helvetica``)
    or to a raw font dictionary (``<< ... >>``).
    """

    content: str
    size: tuple[float, float] = A4
    extra: str = ""  # e.g. "/Rotate 90 /CropBox [...]"
    fonts: dict[str, str] = field(default_factory=lambda: {"F1": "Helvetica"})
    resources: str = ""  # extra resource entries, e.g. "/XObject << /Im1 @img >>"

    @classmethod
    def text_lines(
        cls, lines: list[str], size: tuple[float, float] = A4, extra: str = "", font_size: int = 12
    ) -> Page:
        y = size[1] - 72
        ops = []
        for line in lines:
            ops.append(f"BT /F1 {font_size} Tf 72 {y:.2f} Td ({esc(line)}) Tj ET")
            y -= font_size * 1.6
        return cls(content="\n".join(ops), size=size, extra=extra)


def build_pdf(
    pages: list[Page],
    objects: dict[str, bytes] | None = None,
    catalog_extra: str = "",
    page_refs: bool = False,
) -> bytes:
    """Serialize pages into a complete PDF with a valid xref table."""
    bodies: list[bytes] = []

    def add(body: bytes) -> int:
        bodies.append(body)
        return len(bodies)

    catalog = add(b"")  # placeholders, filled below
    pages_obj = add(b"")
    page_ids = [add(b"") for _ in pages] if page_refs else []
    named = {name: add(body) for name, body in (objects or {}).items()}
    named.update({f"page{n}": i for n, i in enumerate(page_ids, start=1)})

    def refs(text: str) -> str:
        return re.sub(r"@(\w+)", lambda m: f"{named[m.group(1)]} 0 R", text)

    # Extra objects may reference each other too. Only known names are replaced, so
    # binary data (images) that happens to contain "@" is left alone; stream bodies are
    # resolved in their dictionary only, before the "stream" keyword.
    pattern = re.compile(rb"@(" + b"|".join(re.escape(n.encode()) for n in named) + rb")\b")
    for name, obj_id in named.items():
        if name not in (objects or {}):
            continue  # a page placeholder, filled below
        body = bodies[obj_id - 1]
        head, sep, tail = body.partition(b"stream\n")
        head = pattern.sub(lambda m: f"{named[m.group(1).decode()]} 0 R".encode(), head)
        bodies[obj_id - 1] = head + sep + tail  # /Length counts stream data only: unchanged

    font_ids: dict[str, int] = {}
    kids: list[int] = []
    for number, page in enumerate(pages):
        font_refs = []
        for name, spec in page.fonts.items():
            if spec not in font_ids:
                body = (
                    refs(spec)
                    if spec.startswith("<<")
                    else f"<< /Type /Font /Subtype /Type1 /BaseFont /{spec} "
                    "/Encoding /WinAnsiEncoding >>"
                )
                font_ids[spec] = add(body.encode("latin-1"))
            font_refs.append(f"/{name} {font_ids[spec]} 0 R")
        content_id = add(stream(refs(page.content)))
        extra_res = f"{refs(page.resources)} " if page.resources else ""
        w, h = page.size
        body = (
            f"<< /Type /Page /Parent {pages_obj} 0 R /MediaBox [0 0 {w:g} {h:g}] "
            f"/Resources << /Font << {' '.join(font_refs)} >> {extra_res}>> "
            f"/Contents {content_id} 0 R {refs(page.extra)}>>".encode()
        )
        if page_refs:
            bodies[page_ids[number] - 1] = body
            kids.append(page_ids[number])
        else:
            kids.append(add(body))
    bodies[catalog - 1] = (
        f"<< /Type /Catalog /Pages {pages_obj} 0 R {refs(catalog_extra)}>>".encode()
    )
    kid_refs = " ".join(f"{k} 0 R" for k in kids)
    bodies[pages_obj - 1] = f"<< /Type /Pages /Kids [{kid_refs}] /Count {len(kids)} >>".encode()

    out = bytearray(b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(bodies, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(bodies) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(bodies) + 1} /Root {catalog} 0 R >>\n"
        f"startxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


def simple_pdf(pages: int = 1, lines_per_page: int = 3) -> bytes:
    """Clean multi-page document with a page marker on every page."""
    return build_pdf(
        [
            Page.text_lines(
                [f"Page {n} of {pages}"]
                + [f"Line {i} of the test document." for i in range(1, lines_per_page + 1)]
            )
            for n in range(1, pages + 1)
        ]
    )


def tounicode_cmap(mapping: dict[int, str]) -> bytes:
    """A ToUnicode CMap for single-byte codes."""
    entries = "\n".join(f"<{code:02X}> <{ord(ch):04X}>" for code, ch in mapping.items())
    return (
        "/CIDInit /ProcSet findresource begin\n12 dict begin\nbegincmap\n/CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        f"{len(mapping)} beginbfchar\n{entries}\nendbfchar\n"
        "endcmap\nCMapName currentdict /CMap defineresource pop\nend\nend"
    ).encode()


def font_mapping_pdf(shown: str, said: str, label: str = "Status:") -> bytes:
    """Glyphs draw ``shown`` while ToUnicode maps the same codes to ``said``."""
    assert len(shown) == len(said)
    codes = range(1, len(shown) + 1)
    differences = " ".join(f"/{ch}" for ch in shown)
    font = (
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold "
        f"/Encoding << /Type /Encoding /Differences [1 {differences}] >> /ToUnicode @cmap >>"
    )
    hexcodes = "".join(f"{c:02X}" for c in codes)
    content = (
        f"BT /F1 14 Tf 72 730 Td ({esc(label)}) Tj ET\nBT /F3 30 Tf 72 690 Td <{hexcodes}> Tj ET"
    )
    page = Page(content=content, fonts={"F1": "Helvetica", "F3": font})
    cmap = tounicode_cmap(dict(zip(codes, said, strict=True)))
    return build_pdf([page], {"cmap": stream(cmap)})


def gray_image(width: int, height: int, value: int = 255) -> bytes:
    """An uncompressed 8-bit gray image XObject filled with one value."""
    return stream(
        bytes([value]) * (width * height),
        f"/Type /XObject /Subtype /Image /Width {width} /Height {height} "
        "/ColorSpace /DeviceGray /BitsPerComponent 8 ",
    )


def form_xobject(content: str, bbox: tuple[float, float, float, float], fonts: str = "") -> bytes:
    """A Form XObject. ``fonts`` is a raw font resource body such as ``/F1 @helv``."""
    x0, y0, x1, y1 = bbox
    return stream(
        content,
        f"/Type /XObject /Subtype /Form /BBox [{x0:g} {y0:g} {x1:g} {y1:g}] "
        f"/Resources << /Font << {fonts} >> >> ",
    )


HELVETICA = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"


def pil_image_xobject(image: Image.Image) -> bytes:
    """A Flate-compressed 8-bit gray image XObject from a PIL image."""
    gray = image.convert("L")
    data = zlib.compress(gray.tobytes(), 9)
    return stream(
        data,
        f"/Type /XObject /Subtype /Image /Width {gray.width} /Height {gray.height} "
        "/ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode ",
    )


def text_image(text: str, px: int, ink: int = 0, paper: int = 255) -> Image.Image:
    """A picture of ``text`` drawn ``px`` pixels high (harmless test words only)."""
    font = ImageFont.load_default(size=px)
    left, top, right, bottom = font.getbbox(text)
    pad = px // 2
    image = Image.new("L", (right - left + 2 * pad, bottom - top + 2 * pad), paper)
    ImageDraw.Draw(image).text((pad - left, pad - top), text, fill=ink, font=font)
    return image


def lines_image(lines: list[str], px: int, paper: int = 255) -> Image.Image:
    """A picture of several lines of black text, like a scanned page (harmless words only)."""
    pictures = [text_image(line, px, paper=paper) for line in lines]
    width = max(p.width for p in pictures)
    image = Image.new("L", (width, sum(p.height for p in pictures)), paper)
    y = 0
    for p in pictures:
        image.paste(p, (0, y))
        y += p.height
    return image
