"""Hard-to-see text: faint or tiny words, measured on the page image and from the file."""

from PIL import Image, ImageDraw

from scanner.compare.align import RawDiff
from scanner.compare.normalize import Token
from scanner.compare.visibility import (
    ocr_hard_to_see,
    static_hard_to_see,
    word_contrast,
)
from scanner.config import ScannerSettings
from scanner.models import (
    BBox,
    DifferenceType,
    FindingType,
    OcrWord,
    PageOcr,
    Severity,
    StaticFinding,
)

DPI = 72  # one pixel per point keeps the boxes easy to read
BOX = BBox(x0=20, y0=20, x1=80, y1=40)


def _page(ink: int, paper: int = 255) -> Image.Image:
    image = Image.new("L", (200, 100), paper)
    draw = ImageDraw.Draw(image)
    for x in range(24, 76, 6):  # strokes inside BOX, like letters
        draw.rectangle((x, 24, x + 2, 36), fill=ink)
    return image


def _ocr(*words: tuple[str, BBox, int]) -> PageOcr:
    return PageOcr(
        page=1,
        engine="test",
        words=[OcrWord(text=t, bbox=b, conf=95, line=line) for t, b, line in words],
    )


def test_black_text_has_high_contrast() -> None:
    c = word_contrast(_page(ink=0), BOX, DPI)
    assert c is not None and c > 15


def test_faint_text_has_low_contrast() -> None:
    c = word_contrast(_page(ink=240), BOX, DPI)
    assert c is not None and c < 1.5


def test_contrast_uses_the_background_around_the_word() -> None:
    # Light text on a dark box is not faint: the background is measured locally.
    image = Image.new("L", (200, 100), 255)
    ImageDraw.Draw(image).rectangle((0, 0, 120, 70), fill=20)
    draw = ImageDraw.Draw(image)
    for x in range(24, 76, 6):
        draw.rectangle((x, 24, x + 2, 36), fill=250)
    c = word_contrast(image, BOX, DPI)
    assert c is not None and c > 10


def test_contrast_of_a_tiny_box_is_not_measured() -> None:
    assert word_contrast(_page(0), BBox(x0=20, y0=20, x1=22, y1=22), DPI) is None


def test_faint_ocr_words_are_grouped_and_kept_apart_from_clear_ones(
    settings: ScannerSettings,
) -> None:
    image = Image.new("L", (300, 100), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 40, 30), fill=0)  # "Total" clear
    draw.rectangle((60, 10, 90, 30), fill=245)  # "450" faint
    draw.rectangle((110, 10, 140, 30), fill=245)  # "EUR" faint
    ocr = _ocr(
        ("Total", BBox(x0=8, y0=8, x1=42, y1=32), 1),
        ("450", BBox(x0=58, y0=8, x1=92, y1=32), 1),
        ("EUR", BBox(x0=108, y0=8, x1=142, y1=32), 1),
    )
    found = ocr_hard_to_see(ocr, image, DPI, settings)
    assert len(found) == 1
    assert found[0].diff.page_text == "450 EUR" and found[0].diff.note == "faint"
    assert found[0].diff.type == DifferenceType.HARD_TO_SEE_TEXT
    assert found[0].words == (1, 2)
    assert "number" in {k.value for k in found[0].diff.kinds}


def test_tiny_ocr_line_is_flagged_by_its_height_on_the_page(settings: ScannerSettings) -> None:
    image = Image.new("L", (300, 100), 255)
    ImageDraw.Draw(image).rectangle((10, 10, 60, 12), fill=0)
    ocr = _ocr(("refund", BBox(x0=10, y0=10, x1=60, y1=12.5), 1))
    found = ocr_hard_to_see(ocr, image, DPI, settings)
    assert [f.diff.note for f in found] == ["tiny"]


def test_short_word_on_a_normal_line_is_not_tiny(settings: ScannerSettings) -> None:
    image = Image.new("L", (300, 100), 255)
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 10, 40, 24), fill=0)
    draw.rectangle((50, 18, 54, 24), fill=0)
    ocr = _ocr(
        ("Total", BBox(x0=10, y0=10, x1=40, y1=24), 1),
        ("a", BBox(x0=50, y0=18, x1=54, y1=24), 1),  # 6 pt box, 14 pt line
    )
    assert ocr_hard_to_see(ocr, image, DPI, settings) == []


def test_threshold_comes_from_settings(settings: ScannerSettings) -> None:
    image = Image.new("L", (300, 100), 255)
    ImageDraw.Draw(image).rectangle((10, 10, 60, 14), fill=0)
    ocr = _ocr(("refund", BBox(x0=10, y0=10, x1=60, y1=14), 1))  # 4 pt line
    assert ocr_hard_to_see(ocr, image, DPI, settings) == []
    strict = settings.model_copy(update={"ocr_min_word_height_pt": 5.0})
    assert len(ocr_hard_to_see(ocr, image, DPI, strict)) == 1


def _static(kind: FindingType, text: str, box: BBox) -> StaticFinding:
    return StaticFinding(
        type=kind, check="test", page=1, severity=Severity.HIGH, text=text, box=box
    )


def test_static_tiny_and_faint_pdf_text_become_hard_to_see() -> None:
    found = static_hard_to_see(
        1,
        [
            _static(FindingType.TINY_TEXT, "not refundable", BOX),
            _static(FindingType.LOW_CONTRAST_TEXT, "pay 900", BBox(x0=0, y0=60, x1=50, y1=70)),
            _static(FindingType.INVISIBLE_TEXT, "other", BBox(x0=0, y0=80, x1=50, y1=90)),
        ],
        [],
    )
    assert [(d.file_text, d.note) for d in found] == [
        ("not refundable", "tiny"),
        ("pay 900", "faint"),
    ]
    assert all(d.page_tokens == () for d in found)


def test_static_finding_is_not_repeated_where_ocr_already_flagged_it() -> None:
    ocr_diff = RawDiff(
        DifferenceType.HARD_TO_SEE_TEXT,
        1,
        None,
        (Token("x", "x", 1, BOX),),
        (),
        frozenset(),
    )
    extra = RawDiff(DifferenceType.EXTRA_TEXT, 1, None, (), (Token("x", "x", 1, BOX),), frozenset())
    static = [_static(FindingType.TINY_TEXT, "not refundable", BOX)]
    assert static_hard_to_see(1, static, [ocr_diff]) == []
    assert len(static_hard_to_see(1, static, [extra])) == 1  # hidden and hard to see both
