"""Font text maps: ToUnicode entries that disagree with the glyphs, look suspicious, or are missing.

For a simple font, the glyph drawn for a code is named by the font's encoding (a base
encoding plus /Differences). The ToUnicode map says what text that code extracts as.
When the glyph is named "A" and ToUnicode says "D", the page shows one letter and the
file says another: the font-mapping attack. Only glyphs with standard names can be
checked; an embedded font whose drawings differ from their names is not detectable
here (OCR catches it).
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

import pikepdf

# pypdf's Adobe Glyph List and base encodings. Private API of a pinned dependency:
# tests/test_check_fonts.py fails if it moves.
from pypdf._codecs import _mac_encoding, _std_encoding, _win_encoding, adobe_glyphs

from scanner.checks.context import PageContext
from scanner.checks.layers import MAX_DEPTH, MAX_NODES, TooComplex, page_resources
from scanner.models import FindingType, Severity, StaticFinding

NAME = "fonts"
MAX_CMAP_BYTES = 2 * 1024 * 1024
MAX_CMAP_ENTRIES = 70_000
MAX_EXAMPLES = 8
MAX_FONT_NAME = 80

BASE_ENCODINGS: dict[str, list[str]] = {
    "/WinAnsiEncoding": _win_encoding,
    "/MacRomanEncoding": _mac_encoding,
    "/StandardEncoding": _std_encoding,
}
# The standard 14 fonts that use StandardEncoding when no encoding is given.
_STANDARD_TEXT_FONTS = re.compile(r"^(Helvetica|Times|Courier)")
_TOKENS = re.compile(
    rb"<([0-9A-Fa-f\s]*)>|(\[)|(\])|(beginbfchar|endbfchar|beginbfrange|endbfrange)"
)
_UNI = re.compile(r"^uni((?:[0-9A-F]{4})+)$")
_U = re.compile(r"^u([0-9A-F]{4,6})$")


class CMapTooLarge(Exception):
    pass


# --- ToUnicode CMap ------------------------------------------------------------------


def _hex(token: bytes) -> bytes:
    digits = re.sub(rb"\s", b"", token)
    if len(digits) % 2:
        digits += b"0"
    return bytes.fromhex(digits.decode("ascii"))


def _utf16(raw: bytes) -> str:
    if len(raw) % 2:
        raw = b"\x00" + raw
    return raw.decode("utf-16-be", errors="replace")


def parse_tounicode(data: bytes) -> dict[int, str]:
    """Code -> text from the bfchar and bfrange sections. Bounded in size and entries."""
    if len(data) > MAX_CMAP_BYTES:
        raise CMapTooLarge
    out: dict[int, str] = {}
    section: str | None = None
    pending: list[Any] = []
    in_array = False
    array: list[bytes] = []
    for m in _TOKENS.finditer(data):
        hexval, open_, close, keyword = m.groups()
        if keyword is not None:
            section = keyword.decode()[5:] if keyword.startswith(b"begin") else None
            pending, in_array = [], False
            continue
        if section is None:
            continue
        if open_ is not None:
            in_array, array = True, []
            continue
        if close is not None:
            in_array = False
            pending.append(list(array))
        elif in_array:
            array.append(_hex(hexval))
            continue
        else:
            pending.append(_hex(hexval))
        if section == "bfchar" and len(pending) == 2:
            src, dst = pending
            if isinstance(src, bytes) and isinstance(dst, bytes):
                out[int.from_bytes(src, "big")] = _utf16(dst)
            pending = []
        elif section == "bfrange" and len(pending) == 3:
            lo_b, hi_b, dst = pending
            pending = []
            if not isinstance(lo_b, bytes) or not isinstance(hi_b, bytes):
                continue
            lo, hi = int.from_bytes(lo_b, "big"), int.from_bytes(hi_b, "big")
            if hi < lo:
                continue
            if hi - lo + len(out) > MAX_CMAP_ENTRIES:
                raise CMapTooLarge
            if isinstance(dst, list):
                for i, d in enumerate(dst[: hi - lo + 1]):
                    out[lo + i] = _utf16(d)
            elif dst:
                base = int.from_bytes(dst, "big")
                width = len(dst)
                for i in range(hi - lo + 1):
                    out[lo + i] = _utf16(((base + i) % (1 << (8 * width))).to_bytes(width, "big"))
        if len(out) > MAX_CMAP_ENTRIES:
            raise CMapTooLarge
    return out


# --- glyph names ---------------------------------------------------------------------


def glyph_text(name: str) -> str | None:
    """Unicode for a glyph name (Adobe Glyph List rules), or None if it is not standard."""
    base = name.split(".", 1)[0]
    if not base:
        return None
    if "_" in base:  # ligature such as f_f_i
        parts = [glyph_text(p) for p in base.split("_")]
        return None if any(p is None for p in parts) else "".join(p for p in parts if p)
    known = adobe_glyphs.get("/" + base)
    if known is not None:
        return str(known)
    if m := _UNI.match(base):
        digits = m.group(1)
        return "".join(chr(int(digits[i : i + 4], 16)) for i in range(0, len(digits), 4))
    if m := _U.match(base):
        value = int(m.group(1), 16)
        return chr(value) if value <= 0x10FFFF else None
    return None


def _expected(font: pikepdf.Dictionary) -> tuple[dict[int, str], int]:
    """Code -> text the glyph names promise, and the count of non-standard glyph names."""
    enc = font.get("/Encoding")
    base_name: str | None = None
    differences: Any = None
    if isinstance(enc, pikepdf.Name):
        base_name = str(enc)
    elif isinstance(enc, pikepdf.Dictionary):
        if (b := enc.get("/BaseEncoding")) is not None:
            base_name = str(b)
        differences = enc.get("/Differences")
    embedded = any(k in _descriptor(font) for k in ("/FontFile", "/FontFile2", "/FontFile3"))
    standard = _STANDARD_TEXT_FONTS.match(str(font.get("/BaseFont", "")).lstrip("/"))
    if base_name is None and not embedded and standard:
        # A non-embedded standard font falls back to its built-in StandardEncoding.
        base_name = "/StandardEncoding"
    out: dict[int, str] = {}
    table = BASE_ENCODINGS.get(base_name or "")
    if table is not None:
        for code, ch in enumerate(table):
            if ch and unicodedata.category(ch[0]) not in ("Cc", "Cn"):
                out[code] = ch
    unknown = 0
    if isinstance(differences, pikepdf.Array):
        code = 0
        for item in list(differences)[:MAX_NODES]:
            if isinstance(item, int):
                code = int(item)
            elif isinstance(item, pikepdf.Name):
                text = glyph_text(str(item)[1:])
                if text is None:
                    out.pop(code, None)
                    unknown += 1
                elif text:
                    out[code] = text
                code += 1
    return out, unknown


def _descriptor(font: pikepdf.Dictionary) -> pikepdf.Dictionary:
    d = font.get("/FontDescriptor")
    return d if isinstance(d, pikepdf.Dictionary) else pikepdf.Dictionary()


def _suspicious(text: str) -> bool:
    return any(
        unicodedata.category(ch) in ("Co", "Cn", "Cf")
        or (unicodedata.category(ch) == "Cc" and ch not in "\t\n\r")
        for ch in text
    )


def _same(a: str, b: str) -> bool:
    return unicodedata.normalize("NFKC", a) == unicodedata.normalize("NFKC", b)


# --- fonts on the page ---------------------------------------------------------------


def _fonts(res: Any, out: dict[Any, pikepdf.Dictionary], seen: set[Any], depth: int) -> None:
    if not isinstance(res, pikepdf.Dictionary) or depth > MAX_DEPTH:
        return
    fonts = res.get("/Font")
    if isinstance(fonts, pikepdf.Dictionary):
        for _, f in fonts.items():
            if isinstance(f, pikepdf.Dictionary):
                out.setdefault(f.objgen if f.is_indirect else id(f), f)
    xobjects = res.get("/XObject")
    if isinstance(xobjects, pikepdf.Dictionary):
        for _, xo in xobjects.items():
            key = xo.objgen if xo.is_indirect else id(xo)
            if key in seen:
                continue
            seen.add(key)
            if len(seen) + len(out) > MAX_NODES:
                raise TooComplex
            if isinstance(xo, pikepdf.Stream) and str(xo.get("/Subtype", "")) == "/Form":
                _fonts(xo.get("/Resources"), out, seen, depth + 1)


def _finding(
    ctx: PageContext, kind: FindingType, sev: Severity, font: str, **ev: str | int
) -> StaticFinding:
    return StaticFinding(
        type=kind,
        check=NAME,
        page=ctx.number,
        severity=sev,
        box=None,
        evidence={"font": font, **ev},
    )


def _check_font(ctx: PageContext, font: pikepdf.Dictionary) -> list[StaticFinding]:
    subtype = str(font.get("/Subtype", ""))
    name = str(font.get("/BaseFont", "")).lstrip("/")[:MAX_FONT_NAME]
    out: list[StaticFinding] = []
    if subtype == "/Type3":
        out.append(
            _finding(ctx, FindingType.FONT_MAP_MISSING, Severity.LOW, name, reason="type3_font")
        )
    tu = font.get("/ToUnicode")
    mapping: dict[int, str] | None = None
    if isinstance(tu, pikepdf.Stream):
        try:
            mapping = parse_tounicode(tu.read_bytes())
        except CMapTooLarge:
            return [
                *out,
                _finding(
                    ctx, FindingType.FONT_UNCHECKED, Severity.LOW, name, reason="cmap_too_large"
                ),
            ]
    if subtype == "/Type0":
        if mapping is None:
            out.append(
                _finding(
                    ctx, FindingType.FONT_MAP_MISSING, Severity.LOW, name, reason="no_tounicode"
                )
            )
    elif subtype != "/Type3":
        expected, unknown = _expected(font)
        if mapping is None:
            if unknown:
                out.append(
                    _finding(
                        ctx,
                        FindingType.FONT_MAP_MISSING,
                        Severity.LOW,
                        name,
                        reason="nonstandard_glyph_names",
                        glyphs=unknown,
                    )
                )
        else:
            wrong = [
                (code, expected[code], said)
                for code, said in sorted(mapping.items())
                if code in expected and said and not _same(expected[code], said)
            ]
            if wrong:
                out.append(
                    _finding(
                        ctx,
                        FindingType.FONT_MAP_MISMATCH,
                        Severity.HIGH,
                        name,
                        mismatched_codes=len(wrong),
                        examples=", ".join(
                            f"glyph {shown!r} extracts as {said!r}"
                            for _, shown, said in wrong[:MAX_EXAMPLES]
                        ),
                    )
                )
    if mapping:
        odd = [(c, t) for c, t in sorted(mapping.items()) if _suspicious(t)]
        if odd:
            out.append(
                _finding(
                    ctx,
                    FindingType.FONT_MAP_SUSPICIOUS,
                    Severity.MEDIUM,
                    name,
                    codes=len(odd),
                    examples=", ".join(
                        "U+" + "+".join(f"{ord(ch):04X}" for ch in t) for _, t in odd[:MAX_EXAMPLES]
                    ),
                )
            )
    return out


def check(ctx: PageContext) -> list[StaticFinding]:
    if ctx.pike_page is None:
        raise RuntimeError("pikepdf could not open the file")
    fonts: dict[Any, pikepdf.Dictionary] = {}
    _fonts(page_resources(ctx.pike_page), fonts, set(), 0)
    out: list[StaticFinding] = []
    for font in fonts.values():
        out.extend(_check_font(ctx, font))
    return out
