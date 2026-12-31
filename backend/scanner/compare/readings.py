"""The two OCR readings (two resolutions) of a page, and the safe text built from them.

A crafted image or very small print can make OCR misread a word at one resolution.
When the readings differ in a meaningful word (any protected word, or a change larger
than OCR noise), the page needs review and the safe text shows both readings as
"[uncertain: A | B]". One reading is never picked silently.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from rapidfuzz import fuzz

from scanner.compare.align import RawDiff, order_file_lines
from scanner.compare.normalize import Token, tokens_from_lines
from scanner.compare.severity import is_noise, protected_change
from scanner.models import BBox, DifferenceType, OcrWord, PageOcr

NOTHING = "(nothing)"


@dataclass(frozen=True)
class Uncertain:
    diff: RawDiff
    words: tuple[int, ...]  # OCR word indices of the first reading it replaces
    before: int  # when ``words`` is empty: insert before this word index


def _lines(ocr: PageOcr) -> list[list[tuple[str, BBox | None, float | None]]]:
    lines: dict[int, list[tuple[str, BBox | None, float | None]]] = {}
    for w in ocr.words:
        lines.setdefault(w.line, []).append((w.text, None, w.conf))
    return [lines[k] for k in sorted(lines)]


def _with_boxes(tokens: list[Token], words: list[OcrWord]) -> list[Token]:
    return [
        Token(t.text, t.key, t.line, words[t.src[0]].bbox if t.src else None, t.conf, t.src)
        for t in tokens
    ]


def compare_readings(
    first: PageOcr,
    second: PageOcr,
    noise_min_similarity: float,
    line_min_score: float,
    noise_max_conf: float = 0.0,
) -> list[Uncertain]:
    words_a = sorted(first.words, key=lambda w: w.line)
    words_b = sorted(second.words, key=lambda w: w.line)
    lines_a = tokens_from_lines(_lines(first))
    lines_b = tokens_from_lines(_lines(second))
    a = _with_boxes([t for line in lines_a for t in line], words_a)
    b = _with_boxes(order_file_lines(lines_a, lines_b, line_min_score), words_b)
    ka, kb = [t.key for t in a], [t.key for t in b]
    out: list[Uncertain] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, ka, kb, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        pa, pb = "".join(ka[i1:i2]), "".join(kb[j1:j2])
        if pa == pb:
            continue  # spacing only
        kinds = frozenset(protected_change(ka[i1:i2], kb[j1:j2]))
        if not kinds and pa and pb and fuzz.ratio(pa, pb) / 100 >= noise_min_similarity:
            continue  # OCR noise in an ordinary word
        if all(is_noise(t.key, t.conf, noise_max_conf) for t in (*a[i1:i2], *b[j1:j2])):
            continue  # short unsure readings on both sides, such as a signature
        diff = RawDiff(
            DifferenceType.OCR_DISAGREEMENT,
            first.page,
            None,
            tuple(a[i1:i2]),
            tuple(b[j1:j2]),
            kinds,
        )
        covered = tuple(sorted({s for t in a[i1:i2] for s in t.src}))
        before = a[i1].src[0] if i1 < len(a) and a[i1].src else len(words_a)
        out.append(Uncertain(diff, covered, before))
    return out


def build_safe_text(
    ocr: PageOcr, uncertain: list[Uncertain], hard: dict[int, str]
) -> tuple[str, int, int]:
    """Safe text of a page from the first OCR reading, with markers.

    ``hard`` maps OCR word indices to the hard-to-see group they start ("" for the other
    words of a group). Returns the text and the number of each kind of marker.
    """
    words = sorted(ocr.words, key=lambda w: w.line)
    replace: dict[int, str] = {}
    skip: set[int] = set()
    insert: dict[int, list[str]] = {}
    for u in uncertain:
        marker = f"[uncertain: {u.diff.page_text or NOTHING} | {u.diff.file_text or NOTHING}]"
        if u.words:
            replace[u.words[0]] = marker
            skip.update(u.words[1:])
        else:
            insert.setdefault(u.before, []).append(marker)
    lines: list[str] = []
    current: list[str] = []
    line_no: int | None = None
    hard_count = 0
    for i, w in enumerate(words):
        if line_no is not None and w.line != line_no:
            lines.append(" ".join(current))
            current = []
        line_no = w.line
        current.extend(insert.pop(i, []))
        if i in skip:
            continue
        if i in replace:
            current.append(replace[i])
        elif i in hard:
            if hard[i]:
                current.append(f"[hard to see: {hard[i]}]")
                hard_count += 1
        else:
            current.append(w.text)
    for rest in insert.values():
        current.extend(rest)
    if current:
        lines.append(" ".join(current))
    return "\n".join(lines), len(uncertain), hard_count
