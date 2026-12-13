"""Scrollbar geometry for the editor's vertical and horizontal rails."""

VERTICAL_TRACK = "│"
VERTICAL_THUMB = "█"
HORIZONTAL_TRACK = "─"
HORIZONTAL_THUMB = "█"


def needed(total, viewport):
    """Report whether the content is larger than the viewport."""
    return max(0, total) > max(1, viewport)


def thumb(total, viewport, offset, length):
    """Return the thumb as (start, size) inside a track of length cells."""
    length = int(length)
    if length <= 0:
        return None
    total = max(1, int(total))
    viewport = max(1, min(int(viewport), total))
    if total <= viewport:
        return None
    size = max(1, min(length, round(length * viewport / total)))
    travel = length - size
    offset = min(max(0, int(offset)), total - viewport)
    start = 0 if travel <= 0 else round(travel * offset / (total - viewport))
    return min(start, travel), size


def hit(pointer, span):
    """Classify a track cell against the thumb: "thumb", "before" or "after"."""
    if span is None:
        return "before"
    start, size = span
    if pointer < start:
        return "before"
    if pointer >= start + size:
        return "after"
    return "thumb"


def drag_offset(grab, pointer, total, viewport, length):
    """Return the scroll offset that keeps the grabbed thumb cell under the pointer."""
    total = max(1, int(total))
    viewport = max(1, min(int(viewport), total))
    if total <= viewport or length <= 0:
        return 0
    size = thumb(total, viewport, 0, length)[1]
    travel = max(1, length - size)
    start = min(max(0, int(pointer) - int(grab)), travel)
    return min(max(0, round(start * (total - viewport) / travel)), total - viewport)


def grab_offset(pointer, total, viewport, offset, length):
    """Return the cell inside the thumb where a drag started."""
    span = thumb(total, viewport, offset, length)
    if span is None:
        return 0
    return max(0, int(pointer) - span[0])


def page_offset(offset, viewport, total, direction):
    """Return the offset after scrolling one page towards direction (-1 or 1)."""
    step = max(1, int(viewport) - 1) * (-1 if direction < 0 else 1)
    limit = max(0, int(total) - max(1, int(viewport)))
    return min(max(0, int(offset) + step), limit)


def cell(is_thumb, vertical=True):
    """Return the track or thumb character for one scrollbar cell."""
    if vertical:
        return VERTICAL_THUMB if is_thumb else VERTICAL_TRACK
    return HORIZONTAL_THUMB if is_thumb else HORIZONTAL_TRACK
