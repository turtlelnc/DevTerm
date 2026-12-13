// Pure scrollbar geometry for both axes. Callers pass the viewport facts and
// get back cell ranges, so the editor can draw and hit-test without guessing.

export function thumb({ total = 0, viewport = 1, offset = 0 } = {}) {
  const length = Math.max(1, Math.trunc(viewport) || 1);
  const size = Math.max(0, Math.trunc(total) || 0);
  if (size <= length) return { start: 0, size: length, visible: false };
  const height = Math.max(1, Math.round((length * length) / size));
  const span = length - height;
  const limit = Math.max(1, size - length);
  const position = Math.min(1, Math.max(0, Math.trunc(offset) / limit));
  return { start: Math.min(span, Math.round(position * span)), size: height, visible: true };
}

export function hitTest({ total = 0, viewport = 1, offset = 0, length = 1, pointer = 0 } = {}) {
  const track = Math.max(1, Math.trunc(length) || 1);
  const point = Math.trunc(pointer);
  if (point < 0 || point >= track) return "outside";
  const body = thumb({ total, viewport, offset });
  if (!body.visible) return "track";
  if (point < body.start) return "before";
  if (point >= body.start + body.size) return "after";
  return "thumb";
}

/** Offset that keeps the grabbed cell of the thumb under `pointer`. */
export function offsetForThumbDrag({ total = 0, viewport = 1, length = 1, grab = 0, start = 0, pointer = 0 } = {}) {
  const track = Math.max(1, Math.trunc(length) || 1);
  const size = Math.max(0, Math.trunc(total) || 0);
  const view = Math.max(1, Math.trunc(viewport) || 1);
  if (size <= view) return 0;
  const height = Math.max(1, Math.round((track * track) / size));
  const span = Math.max(1, track - height);
  const limit = size - view;
  const target = Math.trunc(pointer) - Math.trunc(grab) - Math.trunc(start);
  const ratio = Math.min(1, Math.max(0, target / span));
  return Math.max(0, Math.min(limit, Math.round(ratio * limit)));
}

/** Offset after clicking the track: one viewport before or after the thumb. */
export function offsetForTrackClick({ total = 0, viewport = 1, offset = 0, length = 1, pointer = 0 } = {}) {
  const view = Math.max(1, Math.trunc(viewport) || 1);
  const limit = Math.max(0, Math.trunc(total) - view);
  const where = hitTest({ total, viewport, offset, length, pointer });
  if (where === "before") return Math.max(0, Math.trunc(offset) - view);
  if (where === "after") return Math.min(limit, Math.trunc(offset) + view);
  return Math.min(limit, Math.max(0, Math.trunc(offset)));
}

/** Scroll helpers shared by wheel input and keyboard paging. */
export function clampOffset(offset, total, viewport) {
  const limit = Math.max(0, Math.trunc(total) - Math.max(1, Math.trunc(viewport) || 1));
  return Math.max(0, Math.min(limit, Math.trunc(offset) || 0));
}
