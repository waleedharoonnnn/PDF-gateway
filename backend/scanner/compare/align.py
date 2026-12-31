"""Align the page (OCR) with one extractor's text and classify every difference.

1. Line matching: each file line is matched to its most similar OCR line, and file lines
   are put in OCR line order. Whole lines listed in another order (pdfium on rotated
   pages, columns) are therefore not a difference, but word and letter order inside a
   line is kept, which is where reading-order tricks live.
2. Word alignment of the two token sequences (difflib, no junk heuristic).
3. Each differing block is classified:
   - spacing only ("UN IT ED" = "UNITED"): ignored
   - same letters in another order: changed order
   - similar enough to be OCR noise, with no protected word changed: ignored
   - otherwise changed text, or extra text (file only) / missing text (page only)
   An extra and a missing block with the same content are one changed-order difference.
"""

from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from rapidfuzz import fuzz, process

from scanner.compare.normalize import Token
from scanner.compare.severity import Kind, protected_change
from scanner.models import BBox, DifferenceType, Extractor, Severity


@dataclass(frozen=True)
class RawDiff:
    type: DifferenceType
    page: int
    extractor: Extractor | None  # None for differences that do not come from an extractor
    page_tokens: tuple[Token, ...]
    file_tokens: tuple[Token, ...]
    kinds: frozenset[Kind]
    whole_page: bool = False  # the file has no text at all for this page
    note: str = ""  # detail for the title, e.g. "faint" or "tiny" for hard-to-see text

    @property
    def severity(self) -> Severity:
        # Invisible characters that spell a message have no innocent use.
        return Severity.HIGH if self.kinds or self.note == "tag_characters" else Severity.MEDIUM

    @property
    def page_key(self) -> str:
        return "".join(t.key for t in self.page_tokens)

    @property
    def file_key(self) -> str:
        return "".join(t.key for t in self.file_tokens)

    @property
    def page_text(self) -> str:
        return " ".join(t.text for t in self.page_tokens)

    @property
    def file_text(self) -> str:
        return " ".join(t.text for t in self.file_tokens)

    @property
    def box(self) -> BBox | None:
        """Where to point on the page: the OCR words, else the file words."""
        side = self.file_tokens if self.type == DifferenceType.EXTRA_TEXT else self.page_tokens
        return union([t.box for t in side]) or union([t.box for t in self.file_tokens])


def union(boxes: list[BBox | None]) -> BBox | None:
    real = [b for b in boxes if b is not None]
    if not real:
        return None
    return BBox(
        x0=min(b.x0 for b in real),
        y0=min(b.y0 for b in real),
        x1=max(b.x1 for b in real),
        y1=max(b.y1 for b in real),
    )


def order_file_lines(
    ocr_lines: list[list[Token]], file_lines: list[list[Token]], min_score: float
) -> list[Token]:
    choices = [" ".join(t.key for t in line) for line in ocr_lines]
    keyed: list[tuple[int, int, list[Token]]] = []
    last = -1
    for i, line in enumerate(file_lines):
        if not line:
            continue
        if choices:
            best = process.extractOne(
                " ".join(t.key for t in line), choices, scorer=fuzz.ratio, score_cutoff=min_score
            )
            if best is not None:
                last = best[2]
        keyed.append((last, i, line))
    keyed.sort(key=lambda x: (x[0], x[1]))
    return [t for _, _, line in keyed for t in line]


def _similarity(a: str, b: str) -> float:
    return fuzz.ratio(a, b) / 100


# A block whose file side is at least this many times longer than its page side is added
# text (often next to a little OCR noise), not a changed word.
BUNDLE_RATIO = 4


def _by_line(tokens: tuple[Token, ...]) -> list[tuple[Token, ...]]:
    lines: dict[int, list[Token]] = {}
    for t in tokens:
        lines.setdefault(t.line, []).append(t)
    return [tuple(v) for v in lines.values()]


def _added(page: int, extractor: Extractor | None, f: tuple[Token, ...]) -> list[RawDiff]:
    """Text only in the file: one difference per line, so each hidden line is listed."""
    return [
        RawDiff(
            DifferenceType.EXTRA_TEXT,
            page,
            extractor,
            (),
            line,
            frozenset(protected_change([], [t.key for t in line])),
        )
        for line in _by_line(f)
    ]


def compare_tokens(
    page: int,
    extractor: Extractor | None,
    page_tokens: list[Token],
    file_tokens: list[Token],
    noise_min_similarity: float,
) -> list[RawDiff]:
    if page_tokens and not file_tokens:
        kinds = frozenset(protected_change([t.key for t in page_tokens], []))
        return [
            RawDiff(
                DifferenceType.MISSING_TEXT,
                page,
                extractor,
                tuple(page_tokens),
                (),
                kinds,
                whole_page=True,
            )
        ]
    a = [t.key for t in page_tokens]
    b = [t.key for t in file_tokens]
    out: list[RawDiff] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        p, f = tuple(page_tokens[i1:i2]), tuple(file_tokens[j1:j2])
        pk, fk = "".join(a[i1:i2]), "".join(b[j1:j2])
        kinds = frozenset(protected_change(a[i1:i2], b[j1:j2]))
        if p and f:
            if pk == fk:
                continue  # spacing only
            if sorted(pk) == sorted(fk):
                out.append(RawDiff(DifferenceType.CHANGED_ORDER, page, extractor, p, f, kinds))
                continue
            if not kinds and _similarity(pk, fk) >= noise_min_similarity:
                continue  # OCR noise
            if len(_by_line(f)) > 1 and len(fk) >= BUNDLE_RATIO * len(pk):
                # The page words are kept as their own difference, never dropped.
                page_kinds = frozenset(protected_change(a[i1:i2], []))
                out.append(RawDiff(DifferenceType.MISSING_TEXT, page, extractor, p, (), page_kinds))
                out.extend(_added(page, extractor, f))
                continue
            out.append(RawDiff(DifferenceType.CHANGED_TEXT, page, extractor, p, f, kinds))
        elif f:
            out.extend(_added(page, extractor, f))
        else:
            out.append(RawDiff(DifferenceType.MISSING_TEXT, page, extractor, p, (), kinds))
    return _pair_moves(out)


def _pair_moves(diffs: list[RawDiff]) -> list[RawDiff]:
    """An extra and a missing block with the same content: the text moved."""
    out: list[RawDiff] = []
    used: set[int] = set()
    for i, d in enumerate(diffs):
        if i in used:
            continue
        if d.type in (DifferenceType.EXTRA_TEXT, DifferenceType.MISSING_TEXT):
            want = (
                DifferenceType.MISSING_TEXT
                if d.type == DifferenceType.EXTRA_TEXT
                else DifferenceType.EXTRA_TEXT
            )
            mine = d.file_key or d.page_key
            for j in range(i + 1, len(diffs)):
                o = diffs[j]
                if j not in used and o.type == want and (o.file_key or o.page_key) == mine:
                    used.add(j)
                    page_side, file_side = (o, d) if d.type == DifferenceType.EXTRA_TEXT else (d, o)
                    out.append(
                        RawDiff(
                            DifferenceType.CHANGED_ORDER,
                            d.page,
                            d.extractor,
                            page_side.page_tokens,
                            file_side.file_tokens,
                            frozenset(),
                        )
                    )
                    break
            else:
                out.append(d)
        else:
            out.append(d)
    return out
