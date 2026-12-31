"""Messages written in invisible Unicode "tag" characters (U+E0020 to U+E007E).

Each one stands for an ASCII character. They draw nothing, so a person never sees them,
but a language model can read them: a way to smuggle instructions into a file. Their one
normal use, the emoji flags that follow U+1F3F4, is left alone.
"""

from __future__ import annotations

import re

from scanner.compare.align import RawDiff
from scanner.compare.normalize import Token
from scanner.compare.severity import protected_change
from scanner.models import BBox, DifferenceType, Extractor, PageResult

NOTE = "tag_characters"
_FLAG = re.compile("\U0001f3f4[\U000e0030-\U000e0039\U000e0061-\U000e007a]{2,7}\U000e007f")
_RUN = re.compile("[\U000e0020-\U000e007e]+")


def hidden_messages(text: str) -> list[str]:
    """The ASCII messages written in tag characters in ``text``."""
    return [
        "".join(chr(ord(c) - 0xE0000) for c in run) for run in _RUN.findall(_FLAG.sub("", text))
    ]


def hidden_character_diffs(page: PageResult) -> list[RawDiff]:
    """One difference for each hidden message in the page's text or labels."""
    sources: list[tuple[str, BBox | None, Extractor | None]] = [
        (ex.text, None, ex.extractor) for ex in page.extractions if ex.error is None
    ]
    sources += [(s.text, s.box, None) for s in page.actual_texts or [] if s.text]
    out: list[RawDiff] = []
    for text, box, extractor in sources:
        for message in hidden_messages(text):
            words = message.split() or [message]
            tokens = tuple(Token(text=w, key=w.casefold(), line=0, box=box) for w in words)
            kinds = frozenset(protected_change([], [t.key for t in tokens]))
            out.append(
                RawDiff(
                    DifferenceType.EXTRA_TEXT,
                    page.page,
                    extractor,
                    (),
                    tokens,
                    kinds,
                    note=NOTE,
                )
            )
    return out
