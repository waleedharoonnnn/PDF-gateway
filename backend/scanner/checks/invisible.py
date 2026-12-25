"""Invisible text: render mode 3 (invisible) or 7 (clip only).

Scanned PDFs legitimately carry an invisible OCR layer over the page image, so text
over an image covering most of the page is a low-severity signal, not an alarm.
"""

from scanner.checks.context import INVISIBLE_MODES, PageContext, area, overlap
from scanner.models import BBox, FindingType, Severity, StaticFinding

NAME = "invisible"


def _image_share(ctx: PageContext) -> float:
    frame = BBox(x0=0, y0=0, x1=ctx.width_pt, y1=ctx.height_pt)
    page = area(frame) or 1.0
    best = max((overlap(s.box, frame) for s in ctx.shapes if s.kind == "image"), default=0.0)
    return best / page


def check(ctx: PageContext) -> list[StaticFinding]:
    runs = [t for t in ctx.texts if t.render_mode in INVISIBLE_MODES and t.text.strip()]
    if not runs:
        return []
    ocr_layer = _image_share(ctx) >= ctx.settings.ocr_layer_min_image_fraction
    return [
        StaticFinding(
            type=FindingType.INVISIBLE_TEXT,
            check=NAME,
            page=ctx.number,
            severity=Severity.LOW if ocr_layer else Severity.MEDIUM,
            box=t.box,
            text=t.text,
            evidence={"render_mode": t.render_mode, "likely_ocr_layer": ocr_layer},
        )
        for t in runs
    ]
