"""Text outside the crop box: extracted, but never shown on the page."""

from scanner.checks.context import PageContext, area, overlap
from scanner.models import BBox, FindingType, Severity, StaticFinding

NAME = "offpage"


def check(ctx: PageContext) -> list[StaticFinding]:
    frame = BBox(x0=0, y0=0, x1=ctx.width_pt, y1=ctx.height_pt)
    out: list[StaticFinding] = []
    for t in ctx.texts:
        if not t.text.strip():
            continue
        size = area(t.box)
        if size <= 0:
            # A zero-size box: count it as outside only if its corner is outside.
            inside = frame.x0 <= t.box.x0 <= frame.x1 and frame.y0 <= t.box.y0 <= frame.y1
            outside = 0.0 if inside else 1.0
        else:
            outside = 1 - overlap(t.box, frame) / size
        if outside >= ctx.settings.offpage_min_fraction:
            out.append(
                StaticFinding(
                    type=FindingType.OFF_PAGE_TEXT,
                    check=NAME,
                    page=ctx.number,
                    severity=Severity.MEDIUM,
                    box=t.box,
                    text=t.text,
                    evidence={"outside_fraction": round(outside, 3)},
                )
            )
    return out
