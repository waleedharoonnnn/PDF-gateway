"""Merging: across extractors, across pages; ids, boxes and attached signals."""

from scanner.compare.align import RawDiff
from scanner.compare.merge import finding_id, merge
from scanner.compare.normalize import Token, key_of
from scanner.models import (
    BBox,
    DifferenceType,
    Extractor,
    FindingType,
    Severity,
    StaticFinding,
)

BOX = BBox(x0=72, y0=130, x1=300, y1=145)


def _tok(text: str, box: BBox | None = BOX) -> Token:
    return Token(text=text, key=key_of(text), line=0, box=box)


def _extra(page: int, extractor: Extractor, text: str = "hidden note", box: BBox | None = BOX):
    return RawDiff(
        DifferenceType.EXTRA_TEXT,
        page,
        extractor,
        (),
        tuple(_tok(w, box) for w in text.split()),
        frozenset(),
    )


def test_same_difference_from_both_extractors_is_one_finding() -> None:
    (f,) = merge([_extra(1, Extractor.PYPDF, box=None), _extra(1, Extractor.PDFIUM)], {})
    assert f.extractors == [Extractor.PDFIUM, Extractor.PYPDF]
    assert f.pages == [1] and f.boxes[0].box == BOX  # the box from pdfium is kept


def test_spacing_does_not_split_a_finding() -> None:
    a = _extra(1, Extractor.PDFIUM, "UN IT ED")
    b = _extra(1, Extractor.PYPDF, "UNITED")
    assert len(merge([a, b], {})) == 1


def test_repeated_on_many_pages_is_one_finding() -> None:
    diffs = [_extra(p, Extractor.PDFIUM) for p in (5, 2, 9)]
    (f,) = merge(diffs, {})
    assert f.pages == [2, 5, 9]
    assert [b.page for b in f.boxes] == [2, 5, 9]


def test_different_differences_stay_apart_and_are_sorted() -> None:
    found = merge([_extra(3, Extractor.PDFIUM, "b"), _extra(1, Extractor.PDFIUM, "a")], {})
    assert [f.pages for f in found] == [[1], [3]]


def test_ids_are_stable() -> None:
    (f,) = merge([_extra(1, Extractor.PDFIUM)], {})
    assert f.id == finding_id(DifferenceType.EXTRA_TEXT, "", "hiddennote")
    assert f.id.startswith("d-") and len(f.id) == 14


def test_signals_attached_when_boxes_overlap() -> None:
    near = StaticFinding(
        type=FindingType.INVISIBLE_TEXT,
        check="invisible",
        page=1,
        severity=Severity.MEDIUM,
        box=BBox(x0=80, y0=132, x1=200, y1=140),
    )
    far = StaticFinding(
        type=FindingType.TINY_TEXT,
        check="tiny",
        page=1,
        severity=Severity.MEDIUM,
        box=BBox(x0=400, y0=700, x1=420, y1=705),
    )
    font = StaticFinding(
        type=FindingType.FONT_MAP_MISMATCH, check="fonts", page=1, severity=Severity.HIGH, box=None
    )
    (f,) = merge([_extra(1, Extractor.PDFIUM)], {1: [near, far, font]})
    assert f.signals == [FindingType.INVISIBLE_TEXT, FindingType.FONT_MAP_MISMATCH]
