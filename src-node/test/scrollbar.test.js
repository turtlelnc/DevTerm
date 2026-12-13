import test from "node:test";
import assert from "node:assert/strict";
import { clampOffset, hitTest, offsetForThumbDrag, offsetForTrackClick, thumb } from "../scrollbar.js";

test("thumb is a proportional slice of the track", () => {
  const top = thumb({ total: 100, viewport: 10, offset: 0 });
  assert.deepEqual(top, { start: 0, size: 1, visible: true });
  const middle = thumb({ total: 100, viewport: 10, offset: 45 });
  assert.equal(middle.start, 5);
  const bottom = thumb({ total: 100, viewport: 10, offset: 90 });
  assert.equal(bottom.start + bottom.size, 10);
});

test("thumb fills the track when the content fits", () => {
  assert.deepEqual(thumb({ total: 5, viewport: 10, offset: 0 }), { start: 0, size: 10, visible: false });
});

test("hitTest separates thumb, track and outside", () => {
  assert.equal(hitTest({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 0 }), "thumb");
  assert.equal(hitTest({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 4 }), "after");
  assert.equal(hitTest({ total: 100, viewport: 10, offset: 90, length: 10, pointer: 2 }), "before");
  assert.equal(hitTest({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 11 }), "outside");
  assert.equal(hitTest({ total: 5, viewport: 10, offset: 0, length: 10, pointer: 3 }), "track");
});

test("thumb drag maps pointer to offset and clamps at both ends", () => {
  assert.equal(offsetForThumbDrag({ total: 100, viewport: 10, length: 10, grab: 0, start: 0, pointer: 0 }), 0);
  assert.equal(offsetForThumbDrag({ total: 100, viewport: 10, length: 10, grab: 0, start: 0, pointer: 9 }), 90);
  assert.equal(offsetForThumbDrag({ total: 100, viewport: 10, length: 10, grab: 0, start: 0, pointer: 40 }), 90);
  assert.equal(offsetForThumbDrag({ total: 100, viewport: 10, length: 10, grab: 0, start: 5, pointer: 4 }), 0);
});

test("track click jumps one page and stops at the ends", () => {
  assert.equal(offsetForTrackClick({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 9 }), 10);
  assert.equal(offsetForTrackClick({ total: 100, viewport: 10, offset: 90, length: 10, pointer: 0 }), 80);
  assert.equal(offsetForTrackClick({ total: 100, viewport: 10, offset: 90, length: 10, pointer: 9 }), 90);
});

test("the same geometry serves the horizontal axis", () => {
  const geometry = thumb({ total: 200, viewport: 50, offset: 0 });
  assert.equal(geometry.visible, true);
  assert.equal(geometry.size, 13);
  assert.equal(offsetForThumbDrag({ total: 200, viewport: 50, length: 50, grab: 0, start: 0, pointer: 49 }), 150);
  assert.equal(hitTest({ total: 200, viewport: 50, offset: 0, length: 50, pointer: 30 }), "after");
});

test("clampOffset keeps scrolling inside the document", () => {
  assert.equal(clampOffset(-5, 100, 10), 0);
  assert.equal(clampOffset(500, 100, 10), 90);
  assert.equal(clampOffset(4, 5, 10), 0);
});
