"""Merge raw differences into findings.

- The same difference found by several extractors is one finding listing them all.
- The same difference repeated on many pages (for example hidden text in a footer) is
  one finding with a list of pages and a box per page.
Two differences are the same when type, page-side words and file-side words match after
normalization (spacing ignored).
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from scanner.checks.context import overlap
from scanner.compare.align import RawDiff, union
from scanner.compare.titles import explanation, title
from scanner.models import (
    DifferenceType,
    Extractor,
    Finding,
    FindingType,
    PageBox,
    Severity,
    StaticFinding,
)

_EXTRACTOR_ORDER = list(Extractor)
_SEVERITY_RANK = {Severity.LOW: 0, Severity.MEDIUM: 1, Severity.HIGH: 2}


def _rank(extractor: Extractor | None) -> int:
    return len(_EXTRACTOR_ORDER) if extractor is None else _EXTRACTOR_ORDER.index(extractor)


def finding_id(kind: DifferenceType, page_key: str, file_key: str) -> str:
    digest = hashlib.sha256(f"{kind}|{page_key}|{file_key}".encode()).hexdigest()
    return f"d-{digest[:12]}"


def _signals(
    pages: list[int], boxes: dict[int, PageBox], static: dict[int, list[StaticFinding]]
) -> list[FindingType]:
    found: list[FindingType] = []
    for page in pages:
        box = boxes[page].box
        for s in static.get(page, []):
            near = s.box is None or box is None or overlap(s.box, box) > 0
            if near and s.type not in found:
                found.append(s.type)
    return found


def merge(diffs: list[RawDiff], static: dict[int, list[StaticFinding]]) -> list[Finding]:
    groups: dict[tuple[DifferenceType, str, str, str], list[RawDiff]] = defaultdict(list)
    for d in diffs:
        groups[(d.type, d.page_key, d.file_key, d.note)].append(d)
    findings: list[Finding] = []
    for (kind, pkey, fkey, note), members in groups.items():
        first = min(members, key=lambda d: (d.page, _rank(d.extractor)))
        pages = sorted({d.page for d in members})
        boxes = {
            p: PageBox(page=p, box=union([d.box for d in members if d.page == p])) for p in pages
        }
        extractors = sorted(
            {d.extractor for d in members if d.extractor is not None}, key=_EXTRACTOR_ORDER.index
        )
        severity = max((d.severity for d in members), key=_SEVERITY_RANK.__getitem__)
        findings.append(
            Finding(
                id=finding_id(kind, pkey, fkey + (f"|{note}" if note else "")),
                type=kind,
                severity=severity,
                pages=pages,
                boxes=[boxes[p] for p in pages],
                page_text=first.page_text,
                file_text=first.file_text,
                extractors=extractors,
                title=title(first),
                explanation=explanation(first),
                signals=_signals(pages, boxes, static),
            )
        )
    findings.sort(key=lambda f: (f.pages[0], -_SEVERITY_RANK[f.severity], f.id))
    return findings
