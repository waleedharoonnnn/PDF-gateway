"""Low contrast and text that leaves no ink on the rendered page.

Both compare a text object with the pixels the renderer actually drew in its box:

- low contrast: the text color is almost the background color (white on white, or
  light gray on white). WCAG contrast ratio below ``min_contrast_ratio``.
- not rendered: the text color differs from the background, yet almost no pixel in the
  box changed. Something hid it: a clip path, a layer that is off, a shape on top, a
  soft mask.

Invisible render modes and transparent text have their own checks and are skipped.
"""

from scanner.checks.context import PageContext, TextRun, background, ink_fraction
from scanner.models import BBox, FindingType, Severity, StaticFinding

NAME = "contrast"
MIN_BOX_PIXELS = 24  # boxes smaller than this are too small to judge (the tiny check covers them)
# A thin letter ("i", "l") fills most of its own box, so the box's median is the letter,
# not the background. Text this short is also judged against the pixels around the box.
SHORT_TEXT_CHARS = 2
RING = 0.35  # width of those surroundings, as a share of the box height


def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(v: int) -> float:
        c = v / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(v) for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    la, lb = _luminance(a), _luminance(b)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def _around(ctx: PageContext, box: BBox) -> tuple[int, int, int] | None:
    """Median color of the ring around ``box``, or None when there is no ring."""
    pad = (box.y1 - box.y0) * RING
    wide = BBox(x0=box.x0 - pad, y0=box.y0 - pad, x1=box.x1 + pad, y1=box.y1 + pad)
    outer, inner = ctx.region(wide), ctx.region(box)
    if outer is None or inner is None:
        return None
    all_pixels, own = outer.histogram(), inner.histogram()
    out: list[int] = []
    for channel in range(3):
        hist = [all_pixels[i] - own[i] for i in range(channel * 256, (channel + 1) * 256)]
        half, run = sum(hist) / 2, 0
        if half <= 0:
            return None
        for value, count in enumerate(hist):
            run += count
            if run >= half:
                out.append(value)
                break
    return out[0], out[1], out[2]


def _finding(
    ctx: PageContext, t: TextRun, kind: FindingType, sev: Severity, **ev: float | str
) -> StaticFinding:
    return StaticFinding(
        type=kind, check=NAME, page=ctx.number, severity=sev, box=t.box, text=t.text, evidence=ev
    )


def check(ctx: PageContext) -> list[StaticFinding]:
    s = ctx.settings
    out: list[StaticFinding] = []
    for t in ctx.texts:
        if not t.text.strip() or not t.visible_mode:
            continue
        if t.paint[3] / 255 <= s.transparent_max_alpha:
            continue  # the transparency check reports it
        region = ctx.region(t.box)
        if region is None or region.width * region.height < MIN_BOX_PIXELS:
            continue
        bg = background(region)
        color = (t.paint[0], t.paint[1], t.paint[2])
        ratio = contrast_ratio(color, bg)
        bg_hex = "#{:02x}{:02x}{:02x}".format(*bg)
        if ratio < s.min_contrast_ratio:
            if len(t.text.strip()) <= SHORT_TEXT_CHARS:
                around = _around(ctx, t.box)
                if around is not None and contrast_ratio(color, around) >= s.min_contrast_ratio:
                    continue  # the letter itself filled the box
            out.append(
                _finding(
                    ctx,
                    t,
                    FindingType.LOW_CONTRAST_TEXT,
                    Severity.MEDIUM,
                    contrast_ratio=round(ratio, 3),
                    text_color="#{:02x}{:02x}{:02x}".format(*color),
                    background=bg_hex,
                )
            )
            continue
        ink = ink_fraction(region, s.ink_delta)
        if ink < s.min_ink_fraction:
            out.append(
                _finding(
                    ctx,
                    t,
                    FindingType.TEXT_NOT_RENDERED,
                    Severity.HIGH,
                    ink_fraction=round(ink, 4),
                    background=bg_hex,
                )
            )
    return out
