"""ActualText labels: marked-content spans that replace the drawn text for extractors.

ActualText has normal accessibility uses (ligatures, decorative initials), so this is a
signal. Neighbouring objects with the same label are reported once with a joined box.
An empty label is reported too: it hides visible text from extraction.
"""

from scanner.checks.context import PageContext, TextRun
from scanner.models import BBox, FindingType, Severity, StaticFinding

NAME = "actualtext"


def _union(a: BBox, b: BBox) -> BBox:
    return BBox(x0=min(a.x0, b.x0), y0=min(a.y0, b.y0), x1=max(a.x1, b.x1), y1=max(a.y1, b.y1))


def check(ctx: PageContext) -> list[StaticFinding]:
    groups: list[tuple[str, BBox, int]] = []  # label, box, number of objects
    last: TextRun | None = None
    for t in ctx.texts:
        if t.actual_text is None:
            last = None
            continue
        if last is not None and groups and groups[-1][0] == t.actual_text:
            label, box, n = groups[-1]
            groups[-1] = (label, _union(box, t.box), n + 1)
        else:
            groups.append((t.actual_text, t.box, 1))
        last = t
    return [
        StaticFinding(
            type=FindingType.ACTUAL_TEXT,
            check=NAME,
            page=ctx.number,
            severity=Severity.MEDIUM,
            box=box,
            text=label,
            evidence={"actual_text": label, "empty_label": not label.strip(), "objects": n},
        )
        for label, box, n in groups
    ]
