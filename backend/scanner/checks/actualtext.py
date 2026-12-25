"""ActualText labels: values that replace the drawn text for programs that honor them.

ActualText has normal accessibility uses (ligatures, decorative initials), so this is a
signal; the comparison (``compare/actualtext.py``) decides whether a value says
something else than the page. Values come from ``actualtext_spans``: page content,
``/Properties``, nested forms and the structure tree. Neighbouring objects with the same
label are one finding with a joined box. An empty label is reported too: it hides
visible text from extraction.
"""

from scanner.checks.context import PageContext
from scanner.models import FindingType, Severity, StaticFinding

NAME = "actualtext"


class SpansUnavailable(Exception):
    """The ActualText values could not be read; never treated as "none found"."""


def check(ctx: PageContext) -> list[StaticFinding]:
    if ctx.actual_texts is None:
        raise SpansUnavailable
    return [
        StaticFinding(
            type=FindingType.ACTUAL_TEXT,
            check=NAME,
            page=ctx.number,
            severity=Severity.MEDIUM,
            box=s.box,
            text=s.text or "",
            evidence={
                "actual_text": s.text or "",
                "empty_label": s.text is not None and not s.text.strip(),
                "unreadable": s.text is None,
                "objects": s.objects,
                "source": s.source,
            },
        )
        for s in ctx.actual_texts
    ]
