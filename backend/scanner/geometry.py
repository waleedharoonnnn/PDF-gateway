"""Map PDF user-space boxes into the rendered page frame (see ``scanner.models``)."""

from scanner.models import BBox

Rect = tuple[float, float, float, float]  # x0, y0, x1, y1 in PDF user space (y up)


def normalize_rotation(rotation: int) -> int:
    r = rotation % 360
    if r % 90:
        raise ValueError("rotation must be a multiple of 90")
    return r


def to_display(box: Rect, frame: Rect, rotation: int) -> BBox:
    """Convert a user-space box to top-left coordinates of ``frame`` after rotation.

    ``frame`` is the visible box (usually the crop box) and ``rotation`` the page's
    /Rotate value (clockwise).
    """
    fx0, fy0, fx1, fy1 = frame
    w, h = fx1 - fx0, fy1 - fy0
    r = normalize_rotation(rotation)
    xs, ys = [], []
    for x, y in ((box[0], box[1]), (box[2], box[3])):
        u, v = x - fx0, fy1 - y  # unrotated, top-left origin
        if r == 0:
            px, py = u, v
        elif r == 90:
            px, py = h - v, u
        elif r == 180:
            px, py = w - u, h - v
        else:
            px, py = v, w - u
        xs.append(px)
        ys.append(py)
    return BBox(x0=min(xs), y0=min(ys), x1=max(xs), y1=max(ys))


def shift(box: BBox, dx: float, dy: float) -> BBox:
    return BBox(x0=box.x0 - dx, y0=box.y0 - dy, x1=box.x1 - dx, y1=box.y1 - dy)
