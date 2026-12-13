import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { ReadingState, listEntries, previewMode, readPreview, MAX_PREVIEW_BYTES } from "../reading.js";

function workspace() {
  const root = mkdtempSync(join(tmpdir(), "devterm-reading-"));
  mkdirSync(join(root, "zeta"));
  mkdirSync(join(root, "alpha"));
  writeFileSync(join(root, "notes.md"), "# Title\n\nBody copy.\n");
  writeFileSync(join(root, "main.cpp"), "int main() { return 0; }\n");
  writeFileSync(join(root, "Blob.bin"), Buffer.from([0x00, 0x01, 0x02]));
  return root;
}

test("directories sort before files, each case-insensitively", () => {
  const root = workspace();
  try {
    const names = listEntries(root, new Set()).map((entry) => `${entry.name}${entry.directory ? "/" : ""}`);
    assert.deepEqual(names, ["alpha/", "zeta/", "Blob.bin", "main.cpp", "notes.md"]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("expanded directories contribute their children in place", () => {
  const root = workspace();
  try {
    writeFileSync(join(root, "alpha", "inner.txt"), "inner");
    const rows = listEntries(root, new Set([join(root, "alpha")]));
    const names = rows.map((entry) => entry.name);
    assert.ok(names.includes("inner.txt"));
    assert.ok(names.indexOf("zeta") > names.indexOf("inner.txt"));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("previewMode classifies markdown, text, images and binary", () => {
  const root = workspace();
  try {
    assert.equal(previewMode(join(root, "notes.md")), "markdown");
    assert.equal(previewMode(join(root, "main.cpp")), "text");
    assert.equal(previewMode(join(root, "logo.png")), "image");
    assert.equal(previewMode(join(root, "Blob.bin")), "binary");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("markdown previews render spans, text previews number their lines", () => {
  const root = workspace();
  try {
    const markdown = readPreview(join(root, "notes.md"));
    assert.equal(markdown.mode, "markdown");
    assert.ok(markdown.lines[0].some((span) => span.style === "h1"));
    const code = readPreview(join(root, "main.cpp"));
    assert.equal(code.mode, "text");
    assert.equal(code.lines[0][0].text.trim(), "1");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("files over the limit and binaries show a plain notice", () => {
  const root = workspace();
  try {
    const huge = readPreview(join(root, "main.cpp"), 4);
    assert.equal(huge.mode, "binary");
    assert.match(huge.lines[0][0].text, /preview limit/);
    const binary = readPreview(join(root, "Blob.bin"));
    assert.equal(binary.mode, "binary");
    assert.equal(MAX_PREVIEW_BYTES, 1024 * 1024);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("missing files report instead of throwing", () => {
  const preview = readPreview(join(tmpdir(), "devterm-nothing-here.md"));
  assert.equal(preview.mode, "missing");
  assert.ok(preview.lines.length >= 1);
});

test("the tree state moves, expands and previews", () => {
  const root = workspace();
  try {
    const state = new ReadingState(root);
    assert.equal(state.current().name, "alpha");
    state.move(1);
    assert.equal(state.current().name, "zeta");
    state.move(-1);
    assert.equal(state.expand(), true);
    assert.ok(state.expanded.has(join(root, "alpha")));
    assert.equal(state.collapse(), true);
    const index = state.entries.findIndex((entry) => entry.name === "notes.md");
    state.cursor = index;
    state.loadPreview();
    assert.equal(state.preview.mode, "markdown");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("openPath selects an arbitrary file", () => {
  const root = workspace();
  try {
    const state = new ReadingState(root);
    const target = join(root, "main.cpp");
    assert.equal(state.openPath(target), true);
    assert.equal(state.preview.mode, "text");
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("visible keeps the cursor on screen", () => {
  const root = workspace();
  try {
    const state = new ReadingState(root);
    state.cursor = state.entries.length - 1;
    const rows = state.visible(2);
    assert.equal(rows.length, 2);
    assert.equal(rows[1].selected, true);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
