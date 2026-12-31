"""UTF-16 labels, invisible tag characters and one difference per hidden line."""

import pytest

from scanner.checks.context import decode_pdf_string
from scanner.compare.align import compare_tokens
from scanner.compare.hidden_chars import hidden_messages
from scanner.compare.normalize import tokens_from_lines
from scanner.config import ScannerSettings
from scanner.models import DifferenceType, FindingType
from tests.conftest import of_type, page_checks
from tests.pdfgen import Page, build_pdf


def _tags(text: str) -> str:
    return "".join(chr(0xE0000 + ord(c)) for c in text)


@pytest.mark.parametrize("value", ["ab", "caf\u00e9 \u4e2d", "zero\u200bwidth " + _tags("HI")])
def test_utf16_labels_are_read_exactly(value: str, settings: ScannerSettings) -> None:
    label = "FEFF" + value.encode("utf-16-be").hex()
    content = f"/Span << /ActualText <{label}> >> BDC BT /F1 14 Tf 72 700 Td (ab) Tj ET EMC"
    findings, errors = page_checks(build_pdf([Page(content=content)]), settings)
    assert errors == []
    assert [f.text for f in of_type(findings, FindingType.ACTUAL_TEXT)] == [value]


def test_undecodable_label_bytes_are_reported_as_unreadable() -> None:
    assert decode_pdf_string(b"\xfe\xff\xd8\x00") is None


def test_tag_characters_spell_a_message() -> None:
    assert hidden_messages("coconut " + _tags("C15 TAGS")) == ["C15 TAGS"]
    assert hidden_messages("plain text") == []


def test_emoji_flags_are_not_a_message() -> None:
    assert hidden_messages("\U0001f3f4" + _tags("gbeng") + "\U000e007f") == []


def _tokens(*lines: str):
    words = [[(w, None, None) for w in line.split()] for line in lines]
    return [t for line in tokens_from_lines(words) for t in line]


def test_added_lines_are_listed_one_by_one() -> None:
    page = _tokens("Title", "Bh", "End")
    file = _tokens("Title", "first hidden line here", "second hidden line here", "End")
    found = compare_tokens(1, None, page, file, 0.8)
    assert [(d.type, d.page_text, d.file_text) for d in found] == [
        (DifferenceType.MISSING_TEXT, "Bh", ""),
        (DifferenceType.EXTRA_TEXT, "", "first hidden line here"),
        (DifferenceType.EXTRA_TEXT, "", "second hidden line here"),
    ]
