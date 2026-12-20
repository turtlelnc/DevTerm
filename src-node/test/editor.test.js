import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Editor } from "../editor.js";
import { MISSING_BINARY } from "../agent.js";

function harness({ path = null, columns = 100, rows = 24 } = {}) {
  const frames = [];
  const stream = { columns, rows, write: (chunk) => frames.push(chunk) };
  const input = new EventEmitter();
  input.setRawMode = () => {};
  input.resume = () => {};
  input.pause = () => {};
  const env = { LINES: String(rows), COLUMNS: String(columns), HOME: tmpdir(), PATH: "" };
  const editor = new Editor({ path, output: stream, input, env });
  const press = (name) => editor.handle({ type: "key", name });
  return { editor, frames, input, press, env };
}

function workspace() {
  const root = mkdtempSync(join(tmpdir(), "devterm-editor-"));
  writeFileSync(join(root, "main.cpp"), Array.from({ length: 40 }, (_, index) => `int value${index} = ${index};`).join("\n"));
  writeFileSync(join(root, "notes.md"), "# Notes\n\nSome words.\n");
  return root;
}

test("the layout reserves a tab bar, two rails and two status rows", () => {
  const { editor } = harness();
  const layout = editor.layout();
  assert.equal(layout.rows, 24);
  assert.equal(layout.cols, 100);
  assert.equal(layout.textRows, 19);
  assert.equal(layout.textWidth, 100);
  assert.equal(layout.room, 100 - layout.gutter - 1);
});

test("drawing emits a frame and the second draw is a cursor-only update", () => {
  const { editor, frames } = harness();
  editor.draw();
  const first = frames.join("").length;
  assert.ok(first > 100);
  frames.length = 0;
  editor.draw();
  assert.ok(frames.join("").length < first);
});

test("typing edits the buffer and marks the tab dirty", () => {
  const { editor, press, frames } = harness();
  press("a");
  press("b");
  assert.equal(editor.buffer.buffer.toText(), "ab");
  assert.equal(editor.buffer.buffer.dirty, true);
  press("backspace");
  assert.equal(editor.buffer.buffer.toText(), "a");
  press("ctrl+z");
  assert.equal(editor.buffer.buffer.toText(), "ab");
  editor.draw();
  assert.match(frames.join(""), /\*/);
});

test("the palette opens with Ctrl+K, filters and runs a command", () => {
  const { editor, press } = harness();
  press("ctrl+k");
  assert.equal(editor.mode, "palette");
  for (const char of "read") press(char);
  assert.equal(editor.palette.current().title, "Reading mode");
  press("enter");
  assert.equal(editor.mode, "reading");
  press("escape");
  assert.equal(editor.mode, "editor");
});

test("the palette closes without running anything on Escape", () => {
  const { editor, press } = harness();
  press("ctrl+shift+p");
  press("b");
  press("escape");
  assert.equal(editor.mode, "editor");
  assert.match(editor.message, /^(New file|Opened)/);
});

test("bracketed paste inserts in one edit and undo removes all of it", () => {
  const { editor } = harness();
  editor.handle({ type: "paste", text: "one\r\ntwo\u0000three" });
  assert.equal(editor.buffer.buffer.toText(), "one\ntwothree");
  editor.handle({ type: "key", name: "ctrl+z" });
  assert.equal(editor.buffer.buffer.toText(), "");
});

test("Ctrl+A selects everything and Escape clears the selection", () => {
  const { editor, press } = harness();
  press("a");
  press("ctrl+a");
  assert.equal(editor.buffer.buffer.hasSelection(), true);
  press("escape");
  assert.equal(editor.buffer.buffer.hasSelection(), false);
});

test("clicking selects, dragging extends and double click selects the word", () => {
  const root = workspace();
  try {
    const { editor } = harness({ path: join(root, "main.cpp") });
    const layout = editor.layout();
    editor.handle({ type: "mouse", action: "press", x: layout.gutter + 5, y: 2, shift: false });
    assert.deepEqual([editor.buffer.buffer.row, editor.buffer.buffer.col], [0, 5 - 1]);
    editor.handle({ type: "mouse", action: "drag", x: layout.gutter + 11, y: 2, shift: false });
    assert.equal(editor.buffer.buffer.selectedText(), "value0");
    editor.handle({ type: "mouse", action: "release", x: 0, y: 0, shift: false });
    editor.handle({ type: "key", name: "escape" });
    editor.click = { row: -1, col: -1, at: 0, count: 0 };
    for (const _ of [1, 2]) editor.handle({ type: "mouse", action: "press", x: layout.gutter + 6, y: 2, shift: false });
    assert.equal(editor.buffer.buffer.selectedText(), "value0");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("the vertical rail scrolls and hides when the file fits", () => {
  const root = workspace();
  try {
    const { editor } = harness({ path: join(root, "main.cpp") });
    const layout = editor.layout();
    assert.equal(editor.verticalVisible(), true);
    editor.handle({ type: "mouse", action: "press", x: layout.gutter + layout.room + 1, y: 19, shift: false });
    assert.ok(editor.buffer.buffer.top > 0);
    editor.handle({ type: "mouse", action: "wheel-up", x: 10, y: 5, shift: false });
    assert.equal(editor.buffer.buffer.top >= 0, true);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("the agent sidebar reports a missing binary and keeps the editor alive", () => {
  const { editor, press } = harness();
  press("ctrl+shift+c");
  assert.equal(editor.mode, "sidebar");
  assert.equal(editor.sidebar.session.transcript[0].text, MISSING_BINARY);
  press("h");
  press("i");
  assert.equal(editor.sidebar.draft, "hi");
  press("enter");
  assert.equal(editor.sidebar.draft, "");
  press("ctrl+shift+c");
  assert.equal(editor.mode, "editor");
});

test("Escape cancels a busy agent instead of closing the pane", () => {
  const { editor, press } = harness();
  press("ctrl+shift+c");
  editor.sidebar.session.busy = true;
  press("escape");
  assert.equal(editor.mode, "sidebar");
});

test("settings open with F6 and Escape returns", () => {
  const { editor, press } = harness();
  press("f6");
  assert.equal(editor.mode, "settings");
  press("down");
  assert.equal(editor.settings.selected, 1);
  press("escape");
  assert.equal(editor.mode, "editor");
});

test("reading mode previews a file and Escape goes back", () => {
  const root = workspace();
  try {
    const { editor, press } = harness({ path: join(root, "main.cpp") });
    press("f8");
    assert.equal(editor.mode, "reading");
    press("down");
    press("enter");
    assert.ok(editor.reading.preview.lines.length > 0);
    press("escape");
    assert.equal(editor.mode, "editor");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("tabs cycle with Ctrl+N and Ctrl+P and F4 opens a new one", () => {
  const { editor, press } = harness();
  press("f4");
  assert.equal(editor.buffers.length, 2);
  const first = editor.buffer.path;
  press("ctrl+n");
  assert.notEqual(editor.buffer.path, first);
  press("ctrl+p");
  assert.equal(editor.buffer.path, first);
});

test("a file that fails to open leaves the editor running with an error", () => {
  const { editor } = harness();
  const opened = editor.openPath(join(tmpdir(), "devterm-does-not-exist.cpp"));
  assert.equal(opened, false);
  assert.match(editor.message, /^Error: cannot open/);
  assert.equal(editor.buffers.length, 1);
});

test("a resize repaints from the new size", () => {
  const { editor, frames } = harness();
  editor.output.columns = 60;
  editor.output.rows = 12;
  editor.reshape();
  assert.equal(editor.screen.cols, 60);
  assert.equal(editor.screen.rows, 12);
  assert.ok(frames.length > 0);
});

test("no-mouse disables reporting entirely", () => {
  const frames = [];
  const stream = { columns: 80, rows: 24, write: (chunk) => frames.push(chunk) };
  const input = new EventEmitter();
  input.setRawMode = () => {};
  input.resume = () => {};
  input.on = () => {};
  const editor = new Editor({ output: stream, input, env: { LINES: "24", COLUMNS: "80", HOME: tmpdir() }, argv: ["--no-mouse"] });
  assert.equal(editor.mouseEnabled, false);
});
test("sidebar keeps a pending draft and positions its caret in cells", () => {
  const { editor, press } = harness();
  press("ctrl+shift+c");
  editor.sidebar.session.busy = true;
  editor.handle({ type: "paste", text: "中文" });
  press("enter");
  assert.equal(editor.sidebar.draft, "中文");
  const layout = editor.layout();
  assert.equal(editor.cursorPosition(layout).col, layout.cols - layout.sidebar + 7);
});

test("horizontal clipping counts Chinese comment cells", () => {
  const { editor } = harness();
  editor.paintSpan(1, 0, 4, 3, 0, "//中文注释", "plain", "//中文注释");
  assert.equal(editor.screen.cells[1].slice(0, 5).map(c => c.text).join(""), " 文  ");
});
