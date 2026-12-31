"""Plain-language titles and one-line explanations, built from fixed templates (no LLM).

Titles quote document text. They are part of the report and must never be logged.
"""

from __future__ import annotations

from scanner.compare.align import RawDiff
from scanner.compare.severity import Kind
from scanner.models import DifferenceType

MAX_QUOTE = 80

EXPLANATIONS: dict[DifferenceType, str] = {
    DifferenceType.EXTRA_TEXT: (
        "A program reading this file gets words that a person looking at the page never sees."
    ),
    DifferenceType.MISSING_TEXT: (
        "A program reading this file does not get these words, although the page shows them."
    ),
    DifferenceType.CHANGED_TEXT: (
        "A person and a program reading this file would read different words here."
    ),
    DifferenceType.CHANGED_ORDER: (
        "A program reading this file gets the same characters in a different order, "
        "which can change the word."
    ),
    DifferenceType.HARD_TO_SEE_TEXT: (
        "A program can read this text, but a person looking at the page may easily miss it."
    ),
    DifferenceType.ACTUAL_TEXT_MISMATCH: (
        "This place carries a hidden label (ActualText). Programs that use it read the "
        "label instead of the words a person sees."
    ),
    DifferenceType.OCR_DISAGREEMENT: (
        "The page was read twice at different resolutions and the readings disagree, "
        "so the words on the page are uncertain."
    ),
}
HIGH_NOTE = " Numbers, dates, negations and approve or reject words can reverse the meaning."


def quote(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > MAX_QUOTE:
        text = text[: MAX_QUOTE - 1].rstrip() + "…"
    return f'"{text}"'


def _first_numbers(d: RawDiff) -> tuple[str, str] | None:
    page = [t.text for t in d.page_tokens if any(c.isdigit() for c in t.key)]
    file = [t.text for t in d.file_tokens if any(c.isdigit() for c in t.key)]
    for p, f in zip(page, file, strict=False):
        if p != f:
            return p, f
    return None


def title(d: RawDiff) -> str:
    p, f = d.page_text, d.file_text
    if d.note == "tag_characters":
        return f"Invisible characters spell a hidden message: {quote(f)}"
    match d.type:
        case DifferenceType.EXTRA_TEXT:
            return f"The file has text that is not on the page: {quote(f)}"
        case DifferenceType.MISSING_TEXT:
            if d.whole_page:
                return "The file has no text for this page, only the page image has words"
            return f"Words on the page are missing from the file: {quote(p)}"
        case DifferenceType.CHANGED_ORDER:
            unit = "letters" if len(d.page_tokens) == 1 else "words"
            return (
                f"The {unit} are in a different order: the page shows {quote(p)}, "
                f"the file says {quote(f)}"
            )
        case DifferenceType.HARD_TO_SEE_TEXT:
            what = {"faint": "Very faint", "tiny": "Very small"}.get(d.note, "Very faint and small")
            return f"{what} text that a person may miss: {quote(p or f)}"
        case DifferenceType.OCR_DISAGREEMENT:
            if d.note == "image":
                return f"A picture on the page holds words the page reading missed: {quote(f)}"
            return (
                f"The page reads {quote(p) if p else 'nothing'} at one resolution "
                f"and {quote(f) if f else 'nothing'} at another"
            )
        case DifferenceType.ACTUAL_TEXT_MISMATCH:
            if Kind.NUMBER in d.kinds and (nums := _first_numbers(d)) is not None:
                return f"A hidden label changes the number from {nums[0]} to {nums[1]}"
            if Kind.DATE in d.kinds:
                return f"A hidden label changes the date from {quote(p)} to {quote(f)}"
            if not f:
                return f"A hidden empty label removes words from the file: {quote(p)}"
            shown = quote(p) if p else "nothing"
            return f"The page shows {shown} but a hidden label says {quote(f)}"
        case DifferenceType.CHANGED_TEXT:
            if Kind.NUMBER in d.kinds and (nums := _first_numbers(d)) is not None:
                return f"A number changes from {nums[0]} to {nums[1]}"
            if Kind.DATE in d.kinds:
                return f"A date changes from {quote(p)} to {quote(f)}"
            return f"The page says {quote(p)} but the file says {quote(f)}"
    raise ValueError(d.type)  # pragma: no cover


IMAGE_EXPLANATION = (
    "A program that pulls the pictures out of this file can read these words, but they "
    "are too small or faint to read on the page."
)


TAG_EXPLANATION = (
    "The file holds Unicode characters that draw nothing, so a person cannot see them, "
    "but an AI can read the message they spell."
)


def explanation(d: RawDiff) -> str:
    if d.note == "tag_characters":
        return TAG_EXPLANATION
    base = IMAGE_EXPLANATION if d.note == "image" else EXPLANATIONS[d.type]
    return base + (HIGH_NOTE if d.kinds else "")
