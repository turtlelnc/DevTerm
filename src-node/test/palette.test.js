import test from "node:test";
import assert from "node:assert/strict";
import { COMMANDS, Palette, rank, score } from "../palette.js";

const titles = (query) => rank(query, COMMANDS).map((command) => command.title);

test("empty query returns every command in registry order", () => {
  const ranked = rank("", COMMANDS);
  assert.equal(ranked.length, COMMANDS.length);
  assert.deepEqual(ranked.map((command) => command.id), COMMANDS.map((command) => command.id));
});

test("typing open, save, build, run, settings, new, reading, chat and agent match", () => {
  const expected = {
    open: "Open file...", save: "Save", build: "Build", run: "Run", settings: "Settings",
    new: "New file", reading: "Reading mode", chat: "Chat with the agent (sidebar)", agent: "Agent (codex)",
  };
  for (const [query, title] of Object.entries(expected)) {
    assert.equal(titles(query)[0], title, query);
  }
});

test("contiguous matches beat scattered ones", () => {
  const contiguous = score("open", "Open file...");
  const scattered = score("open", "O p e n");
  assert.ok(contiguous > scattered);
});

test("prefix matches beat later word matches", () => {
  assert.ok(score("save", "Save") > score("save", "Save as..."));
  assert.ok(score("sav", "Save as...") > score("ve as", "Save as..."));
});

test("ranking is stable for equal scores", () => {
  const items = [{ title: "same" }, { title: "same" }, { title: "same" }];
  const ranked = rank("same", items);
  assert.equal(ranked.length, 3);
  assert.equal(ranked[0], items[0]);
});

test("non-matching queries produce nothing", () => {
  assert.deepEqual(rank("zzzz", COMMANDS), []);
});

test("palette navigation wraps and keeps the selection visible", () => {
  const palette = new Palette();
  palette.open();
  palette.move(-1);
  assert.equal(palette.selected, COMMANDS.length - 1);
  palette.move(1);
  assert.equal(palette.selected, 0);
  palette.rows = 3;
  for (let step = 0; step < 6; step += 1) palette.move(1);
  assert.ok(palette.selected >= palette.top);
  assert.ok(palette.selected < palette.top + palette.rows);
});

test("typing and backspace filter the list", () => {
  const palette = new Palette();
  palette.open();
  palette.type("re");
  assert.ok(palette.items.length < COMMANDS.length);
  palette.backspace();
  palette.backspace();
  assert.equal(palette.items.length, COMMANDS.length);
  palette.type("build");
  palette.clear();
  assert.equal(palette.query, "");
});

test("layout right-aligns the keybinding under a limit of ten rows", () => {
  const palette = new Palette();
  palette.open();
  const rows = palette.layout(30);
  assert.equal(rows.length, 10);
  const first = rows[0];
  assert.ok(first.text.startsWith(" "));
  assert.ok(first.text.length <= 30);
  assert.ok(first.selected);
});

test("every command exposes an id, a title, keys and a run function", () => {
  for (const command of COMMANDS) {
    assert.equal(typeof command.id, "string");
    assert.equal(typeof command.title, "string");
    assert.equal(typeof command.keys, "string");
    assert.equal(typeof command.run, "function");
  }
  const ids = new Set(COMMANDS.map((command) => command.id));
  for (const id of ["new", "open", "save", "save-as", "build", "run", "settings", "find",
    "next-tab", "previous-tab", "close-tab", "reading", "chat", "agent", "quit"]) {
    assert.ok(ids.has(id), id);
  }
});