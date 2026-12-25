"""Normalize text on both sides before comparing: what a reader would call the same word.

- Unicode NFKC (also splits ligatures such as "ﬁ" into "fi")
- soft hyphens and zero-width characters removed
- curly quotes and dashes unified
- a word broken by a hyphen at the end of a line joined again
- whitespace collapsed by splitting into tokens
- comparison keys are case-folded with leading and trailing punctuation removed
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass

from scanner.models import BBox

_REMOVE = dict.fromkeys(map(ord, "\u00ad\u200b\u200c\u200d\u2060\ufeff"), None)
_UNIFY = str.maketrans(
    {
        "\u2018": "'",
        "\u2019": "'",
        "\u201a": "'",
        "\u201b": "'",
        "\u2032": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u201e": '"',
        "\u2033": '"',
        "\u2010": "-",
        "\u2011": "-",
        "\u2012": "-",
        "\u2013": "-",
        "\u2014": "-",
        "\u2015": "-",
        "\u2212": "-",
    }
)


@dataclass(frozen=True)
class Token:
    text: str  # as shown (normalized form, original case and punctuation)
    key: str  # comparison key
    line: int
    box: BBox | None = None
    conf: float | None = None
    src: tuple[int, ...] = ()  # indices of the input words (in reading order) it came from


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFKC", text).translate(_REMOVE).translate(_UNIFY)


def _strip_punct(word: str) -> str:
    start, end = 0, len(word)
    while start < end and unicodedata.category(word[start]).startswith("P"):
        start += 1
    while end > start and unicodedata.category(word[end - 1]).startswith("P"):
        end -= 1
    return word[start:end]


def key_of(word: str) -> str:
    return _strip_punct(normalize_text(word)).casefold()


def _join_hyphenated(lines: list[list[Token]]) -> list[list[Token]]:
    """Join "exam-" at a line end with "ple" at the start of the next line."""
    out = [list(line) for line in lines]
    for i in range(len(out) - 1):
        cur, nxt = out[i], out[i + 1]
        if not cur or not nxt:
            continue
        last, first = cur[-1], nxt[0]
        if len(last.text) > 1 and last.text.endswith("-") and first.text[:1].islower():
            text = last.text[:-1] + first.text
            box = last.box
            if last.box is not None and first.box is not None:
                box = BBox(
                    x0=min(last.box.x0, first.box.x0),
                    y0=min(last.box.y0, first.box.y0),
                    x1=max(last.box.x1, first.box.x1),
                    y1=max(last.box.y1, first.box.y1),
                )
            conf = None
            if last.conf is not None and first.conf is not None:
                conf = min(last.conf, first.conf)
            cur[-1] = Token(
                text=text,
                key=key_of(text),
                line=last.line,
                box=box,
                conf=conf,
                src=last.src + first.src,
            )
            del nxt[0]
    return out


def tokens_from_lines(
    lines: list[list[tuple[str, BBox | None, float | None]]],
) -> list[list[Token]]:
    """Build normalized tokens per line. Words that are only punctuation are dropped."""
    out: list[list[Token]] = []
    index = 0
    for n, line in enumerate(lines):
        toks: list[Token] = []
        for raw, box, conf in line:
            for part in normalize_text(raw).split():
                k = key_of(part)
                if k:
                    toks.append(Token(text=part, key=k, line=n, box=box, conf=conf, src=(index,)))
            index += 1
        out.append(toks)
    joined = _join_hyphenated(out)
    return [[t for t in line if t.key] for line in joined]
