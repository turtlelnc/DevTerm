import test from "node:test";
import assert from "node:assert/strict";
import { charWidth, expandTabs, render, sgr, slice, truncate, visibleWidth } from "../ansi.js";

test("visibleWidth counts East Asian wide characters twice", () => {
  assert.equal(visibleWidth("abc"), 3);
  assert.equal(visibleWidth("\u4e2d\u6587"), 4);
  assert.equal(visibleWidth("a\u4e2db"), 4);
});

test("visibleWidth ignores combining marks", () => {
  assert.equal(visibleWidth("e\u0301"), 1);
  assert.equal(charWidth("\u0301"), 0);
});

test("truncate pads and clips to a cell budget", () => {
  assert.equal(truncate("abc", 5), "abc  ");
  assert.equal(truncate("abcdef", 3), "abc");
  assert.equal(truncate("\u4e2d\u6587", 3), "\u4e2d ");
  assert.equal(truncate("\u4e2d\u6587", 0), "");
});

test("slice takes a horizontal window in cells", () => {
  assert.equal(slice("abcdef", 1, 3), "bcd");
  assert.equal(slice("abcdef", 4, 5), "ef   ");
});

test("expandTabs keeps tab stops", () => {
  assert.equal(expandTabs("a\tb"), "a   b");
  assert.equal(expandTabs("\t", 2), "  ");
});

test("sgr encodes attributes and foreground colours only", () => {
  assert.equal(sgr("bold cyan"), "\x1b[1;36m");
  assert.equal(sgr("reverse bold"), "\x1b[7;1m");
  assert.equal(sgr("plain"), "");
  assert.equal(sgr("cyan", { colour: false }), "");
  assert.equal(sgr("bold cyan", { colour: false }), "\x1b[1m");
  assert.throws(() => sgr("chartreuse"), /unknown style token/);
});

test("render wraps each styled span and resets", () => {
  const body = render([{ text: "hi", style: "bold" }, { text: " there", style: "" }]);
  assert.equal(body, "\x1b[1mhi\x1b[0m there");
});
