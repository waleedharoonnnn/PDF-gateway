"""Transparent text, and text covered by a shape or image drawn after it.

Covering is judged from geometry and drawing order, not pixels, so it also catches an
image that shows different words on top of the real text (the render then has ink).
"""

from scanner.checks.context import PageContext, area, overlap
from scanner.models import FindingType, Severity, StaticFinding

NAME = "covered"


def check(ctx: PageContext) -> list[StaticFinding]:
    s = ctx.settings
    out: list[StaticFinding] = []
    for t in ctx.texts:
        if not t.text.strip() or not t.visible_mode:
            continue
        alpha = t.paint[3] / 255
        if alpha <= s.transparent_max_alpha:
            out.append(
                StaticFinding(
                    type=FindingType.TRANSPARENT_TEXT,
                    check=NAME,
                    page=ctx.number,
                    severity=Severity.MEDIUM,
                    box=t.box,
                    text=t.text,
                    evidence={"opacity": round(alpha, 3)},
                )
            )
            continue
        size = area(t.box)
        if size <= 0:
            continue
        cover = next(
            (
                sh
                for sh in ctx.shapes
                if sh.index > t.index
                and sh.opacity >= s.cover_min_alpha
                and overlap(sh.box, t.box) / size >= s.cover_min_fraction
            ),
            None,
        )
        if cover is not None:
            out.append(
                StaticFinding(
                    type=FindingType.COVERED_TEXT,
                    check=NAME,
                    page=ctx.number,
                    severity=Severity.MEDIUM,
                    box=t.box,
                    text=t.text,
                    evidence={
                        "covered_by": cover.kind,
                        "covered_fraction": round(overlap(cover.box, t.box) / size, 3),
                    },
                )
            )
    return out
