import test from "node:test";
import assert from "node:assert/strict";
import { Screen } from "../screen.js";

function sink() {
  return { text: "", write(chunk) { this.text += chunk; } };
}

test("set and flush paint only the rows that changed", () => {
  const stream = sink();
  const screen = new Screen({ rows: 3, cols: 10, stream });
  screen.set(1, 0, "hello", "bold");
  screen.flush(stream);
  assert.match(stream.text, /\x1b\[2;1H/);
  assert.doesNotMatch(stream.text, /\x1b\[1;1H/);
  stream.text = "";
  screen.flush(stream);
  assert.equal(stream.text, "");
});

test("fill paints a horizontal run and clamps to the frame", () => {
  const screen = new Screen({ rows: 2, cols: 5 });
  screen.fill(0, 2, 10, "#", "dim");
  assert.equal(screen.cells[0].map((cell) => cell.text).join(""), "  ###");
  screen.fill(9, 0, 3, "#");
  assert.equal(screen.cells.length, 2);
});

test("wide characters occupy two cells", () => {
  const screen = new Screen({ rows: 1, cols: 6 });
  screen.set(0, 0, "\u4e2d\u6587", "cyan");
  assert.equal(screen.cells[0][0].text, "\u4e2d");
  assert.equal(screen.cells[0][2].text, "\u6587");
});

test("resize clears the cached frame so the next flush repaints", () => {
  const stream = sink();
  const screen = new Screen({ rows: 2, cols: 4, stream });
  screen.set(0, 0, "abcd");
  screen.flush(stream);
  stream.text = "";
  assert.equal(screen.resize(2, 4), false);
  assert.equal(screen.resize(3, 4), true);
  screen.set(0, 0, "abcd");
  screen.flush(stream);
  assert.notEqual(stream.text, "");
});

test("alternate screen is entered and left exactly once", () => {
  const stream = sink();
  const screen = new Screen({ rows: 1, cols: 1, stream });
  screen.enterAlternateScreen(stream);
  screen.enterAlternateScreen(stream);
  screen.leaveAlternateScreen(stream);
  screen.leaveAlternateScreen(stream);
  assert.equal(stream.text.split("\x1b[?1049h").length - 1, 1);
  assert.equal(stream.text.split("\x1b[?1049l").length - 1, 1);
});

test("writing never throws on a closed stream", () => {
  const screen = new Screen({ rows: 2, cols: 2, stream: null });
  screen.set(0, 0, "ok");
  assert.doesNotThrow(() => screen.flush({ write() { throw new Error("EPIPE"); } }, { cursor: { row: 0, col: 0 } }));
  assert.doesNotThrow(() => screen.flush());
});

test("cursor placement hides and shows the caret", () => {
  const stream = sink();
  const screen = new Screen({ rows: 4, cols: 8, stream });
  screen.flush(stream, { cursor: { row: 2, col: 3 } });
  assert.match(stream.text, /\x1b\[3;4H/);
  stream.text = "";
  screen.flush(stream, { cursor: null });
  assert.match(stream.text, /\x1b\[\?25l/);
});