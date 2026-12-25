"""Tiny text: effective font size (after text and page transforms) below a threshold."""

from scanner.checks.context import PageContext
from scanner.models import FindingType, Severity, StaticFinding

NAME = "tiny"


def check(ctx: PageContext) -> list[StaticFinding]:
    limit = ctx.settings.tiny_text_pt
    return [
        StaticFinding(
            type=FindingType.TINY_TEXT,
            check=NAME,
            page=ctx.number,
            severity=Severity.MEDIUM,
            box=t.box,
            text=t.text,
            evidence={"font_size_pt": round(t.font_size, 3), "threshold_pt": limit},
        )
        for t in ctx.texts
        if t.text.strip() and t.font_size < limit
    ]
