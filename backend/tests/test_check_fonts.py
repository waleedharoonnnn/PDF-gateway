"""Font map check: ToUnicode versus glyph names, suspicious targets, missing maps."""

import pytest

from scanner.checks.fonts import CMapTooLarge, glyph_text, parse_tounicode
from scanner.config import ScannerSettings
from scanner.models import FindingType, Severity
from tests.conftest import ATTACKS, GENERATED, of_type, page_checks
from tests.pdfgen import Page, build_pdf, font_mapping_pdf, form_xobject, stream, tounicode_cmap

MISMATCH = FindingType.FONT_MAP_MISMATCH
SUSPICIOUS = FindingType.FONT_MAP_SUSPICIOUS
MISSING = FindingType.FONT_MAP_MISSING
UNCHECKED = FindingType.FONT_UNCHECKED
BODY = "BT /F1 12 Tf 72 760 Td (Body text) Tj ET"


def _run(pdf: bytes, settings: ScannerSettings):
    findings, errors = page_checks(pdf, settings)
    assert errors == []
    return findings


def _with_font(font: str, objects: dict[str, bytes] | None = None) -> bytes:
    page = Page(content=BODY, fonts={"F1": "Helvetica", "F9": font})
    return build_pdf([page], objects)


def test_pypdf_tables_still_load() -> None:
    # The check relies on pypdf private tables; fail loudly if a pypdf upgrade moves them.
    assert glyph_text("A") == "A" and glyph_text("space") == " "
    from scanner.checks.fonts import BASE_ENCODINGS

    assert BASE_ENCODINGS["/WinAnsiEncoding"][65] == "A"
    assert len(BASE_ENCODINGS["/StandardEncoding"]) == 256


@pytest.mark.parametrize(
    ("name", "text"),
    [
        ("uni0041", "A"),
        ("uni00410042", "AB"),
        ("u1F600", "\U0001f600"),
        ("f_i", "fi"),
        ("a.sc", "a"),
        ("g123", None),
        ("", None),
        ("glyph5", None),
    ],
)
def test_glyph_names(name: str, text: str | None) -> None:
    assert glyph_text(name) == text


def test_parse_bfchar_and_bfrange() -> None:
    cmap = (
        b"2 beginbfchar <01> <0041> <02> <00660069> endbfchar\n"
        b"2 beginbfrange <10> <12> <0061> <20> <21> [<0058> <0059>] endbfrange"
    )
    assert parse_tounicode(cmap) == {1: "A", 2: "fi", 16: "a", 17: "b", 18: "c", 32: "X", 33: "Y"}


def test_parse_limits() -> None:
    with pytest.raises(CMapTooLarge):
        parse_tounicode(b"1 beginbfrange <0000> <FFFFFF> <0041> endbfrange")
    with pytest.raises(CMapTooLarge):
        parse_tounicode(b" " * (3 * 1024 * 1024))


def test_user_fixture_mismatch(settings: ScannerSettings) -> None:
    found = of_type(_run((ATTACKS / "font_mapping.pdf").read_bytes(), settings), MISMATCH)
    assert len(found) == 1
    f = found[0]
    assert f.severity == Severity.HIGH and f.box is None
    assert f.evidence["mismatched_codes"] == 6
    assert "glyph 'A' extracts as 'D'" in str(f.evidence["examples"])


def test_generated_fixture_mismatch(settings: ScannerSettings) -> None:
    data = (GENERATED / "attack_font_mapping_paid_void.pdf").read_bytes()
    assert len(of_type(_run(data, settings), MISMATCH)) == 1


def test_consistent_map_passes(settings: ScannerSettings) -> None:
    assert _run(font_mapping_pdf("PAID", "PAID"), settings) == []


def test_base_encoding_mismatch(settings: ScannerSettings) -> None:
    font = (
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        "/Encoding /WinAnsiEncoding /ToUnicode @cmap >>"
    )
    pdf = _with_font(font, {"cmap": stream(tounicode_cmap({65: "Z", 66: "B"}))})
    found = of_type(_run(pdf, settings), MISMATCH)
    assert len(found) == 1 and found[0].evidence["mismatched_codes"] == 1


@pytest.mark.parametrize("target", ["\ue000", "\u200b", "\u202e", "\x07"])
def test_suspicious_targets(target: str, settings: ScannerSettings) -> None:
    font = "<< /Type /Font /Subtype /Type1 /BaseFont /Custom /ToUnicode @cmap >>"
    pdf = _with_font(font, {"cmap": stream(tounicode_cmap({1: target, 2: "B"}))})
    found = of_type(_run(pdf, settings), SUSPICIOUS)
    assert len(found) == 1
    assert found[0].severity == Severity.MEDIUM and found[0].evidence["codes"] == 1


def test_type0_without_tounicode(settings: ScannerSettings) -> None:
    font = (
        "<< /Type /Font /Subtype /Type0 /BaseFont /CidFont /Encoding /Identity-H "
        "/DescendantFonts [<< /Type /Font /Subtype /CIDFontType2 /BaseFont /CidFont "
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>] >>"
    )
    found = of_type(_run(_with_font(font), settings), MISSING)
    assert [(f.severity, f.evidence["reason"]) for f in found] == [(Severity.LOW, "no_tounicode")]


def test_type3_font(settings: ScannerSettings) -> None:
    font = (
        "<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1 1] /FontMatrix [1 0 0 1 0 0] "
        "/CharProcs << >> /Encoding << /Differences [] >> /FirstChar 0 /LastChar 0 /Widths [0] >>"
    )
    found = of_type(_run(_with_font(font), settings), MISSING)
    assert [f.evidence["reason"] for f in found] == ["type3_font"]


def test_nonstandard_names_without_map(settings: ScannerSettings) -> None:
    font = (
        "<< /Type /Font /Subtype /Type1 /BaseFont /Custom "
        "/Encoding << /Differences [1 /g1 /g2 /A] >> >>"
    )
    found = of_type(_run(_with_font(font), settings), MISSING)
    assert [f.evidence["glyphs"] for f in found] == [2]


def test_huge_cmap_is_unchecked(settings: ScannerSettings) -> None:
    font = "<< /Type /Font /Subtype /Type1 /BaseFont /Custom /ToUnicode @cmap >>"
    pdf = _with_font(font, {"cmap": stream(b"%" * (3 * 1024 * 1024))})
    assert [f.evidence["reason"] for f in of_type(_run(pdf, settings), UNCHECKED)] == [
        "cmap_too_large"
    ]


def test_font_inside_form_xobject(settings: ScannerSettings) -> None:
    bad = (
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
        b"/Encoding /WinAnsiEncoding /ToUnicode @cmap >>"
    )
    form = form_xobject("BT /F1 10 Tf 0 0 Td (AB) Tj ET", (0, 0, 300, 50), "/F1 @bad")
    page = Page(content=BODY + "\nq 1 0 0 1 72 400 cm /Fx Do Q", resources="/XObject << /Fx @fx >>")
    pdf = build_pdf([page], {"cmap": stream(tounicode_cmap({65: "Z"})), "bad": bad, "fx": form})
    assert len(of_type(_run(pdf, settings), MISMATCH)) == 1


def test_clean_fonts_pass(settings: ScannerSettings) -> None:
    for name in ("clean_single.pdf", "clean_rotated_cropped.pdf"):
        assert _run((GENERATED / name).read_bytes(), settings) == []
