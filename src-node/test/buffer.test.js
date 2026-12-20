import test from "node:test";
import assert from "node:assert/strict";
import { TextBuffer, decodeFile, isCodeText, normalizeNewlines, sanitizeInput } from "../buffer.js";

test("insert writes at the cursor and marks the buffer dirty", () => {
  const buffer = new TextBuffer("int main() {\n    return 0;\n}\n");
  buffer.moveTo(1, 12);
  buffer.insert("42");
  assert.equal(buffer.lines[1], "    return 042;");
  assert.equal(buffer.dirty, true);
  assert.deepEqual([buffer.row, buffer.col], [1, 14]);
});

test("undo and redo restore cursor and text", () => {
  const buffer = new TextBuffer("one\ntwo");
  buffer.moveTo(0, 3);
  buffer.insert("!");
  assert.equal(buffer.toText(), "one!\ntwo");
  assert.equal(buffer.undo(), true);
  assert.equal(buffer.toText(), "one\ntwo");
  assert.equal(buffer.redo(), true);
  assert.equal(buffer.toText(), "one!\ntwo");
});

test("multi-line insert splits lines", () => {
  const buffer = new TextBuffer("ab");
  buffer.moveTo(0, 1);
  buffer.insert("1\n2");
  assert.deepEqual(buffer.lines, ["a1", "2b"]);
  assert.deepEqual([buffer.row, buffer.col], [1, 1]);
});

test("deleteBackward joins lines and deleteForward removes characters", () => {
  const buffer = new TextBuffer("ab\ncd");
  buffer.moveTo(1, 0);
  buffer.deleteBackward();
  assert.deepEqual(buffer.lines, ["abcd"]);
  buffer.deleteForward();
  assert.deepEqual(buffer.lines, ["abd"]);
});

test("selection covers both directions and deletes as one edit", () => {
  const buffer = new TextBuffer("alpha beta");
  buffer.moveTo(0, 10);
  buffer.moveTo(0, 6, { extend: true });
  assert.equal(buffer.selectedText(), "beta");
  buffer.deleteSelection();
  assert.equal(buffer.toText(), "alpha ");
  assert.equal(buffer.hasSelection(), false);
});

test("multi-line selection joins with newlines", () => {
  const buffer = new TextBuffer("one\ntwo\nthree");
  buffer.moveTo(0, 1);
  buffer.moveTo(2, 2, { extend: true });
  assert.equal(buffer.selectedText(), "ne\ntwo\nth");
});

test("newline keeps the indent and opens a block", () => {
  const buffer = new TextBuffer("void f() {");
  buffer.moveTo(0, 10);
  buffer.insertNewline({ indentWidth: 4 });
  assert.equal(buffer.toText(), "void f() {\n    ");
  const plain = new TextBuffer("  x");
  plain.moveTo(0, 3);
  plain.insertNewline({ indentWidth: 4 });
  assert.equal(plain.toText(), "  x\n  ");
});

test("bracket pairing closes and skips", () => {
  const buffer = new TextBuffer("int main() ");
  buffer.moveTo(0, 11);
  buffer.typeChar("{", { pairs: true, isCode: true });
  assert.equal(buffer.toText(), "int main() {}");
  assert.equal(buffer.col, 12);
  buffer.typeChar("}", { pairs: true, isCode: true });
  assert.equal(buffer.toText(), "int main() {}");
  assert.equal(buffer.col, 13);
});

test("type definitions get a closing brace and semicolon", () => {
  const buffer = new TextBuffer("struct Point ");
  buffer.moveTo(0, 13);
  buffer.typeChar("{", { pairs: true, isCode: true });
  assert.equal(buffer.toText(), "struct Point {};");
});

test("typing a closer skips an existing one", () => {
  const buffer = new TextBuffer("f()");
  buffer.moveTo(0, 2);
  buffer.typeChar(")", { pairs: true, isCode: true });
  assert.equal(buffer.toText(), "f()");
  assert.equal(buffer.col, 3);
});

test("soft tabs insert spaces up to the next stop", () => {
  const buffer = new TextBuffer("abc");
  buffer.moveTo(0, 3);
  buffer.typeChar("\t", { softTabs: true, indentWidth: 4 });
  assert.equal(buffer.toText(), "abc ");
});

test("wordRangeAt and lineRangeAt describe the text around a point", () => {
  const buffer = new TextBuffer("int answer = 42;");
  assert.deepEqual(buffer.wordRangeAt(0, 8), { start: 4, end: 10 });
  assert.deepEqual(buffer.lineRangeAt(0), { row: 0, start: 0, end: 16 });
});

test("toText and fromText mirror the newline style", () => {
  const buffer = new TextBuffer("a\nb", { newline: "\r\n" });
  assert.equal(buffer.toText(), "a\r\nb");
  buffer.fromText("x\r\ny");
  assert.deepEqual(buffer.lines, ["x", "y"]);
});

test("decodeFile keeps the BOM and newline style and rejects binary", () => {
  const decoded = decodeFile(Buffer.from("\ufeffa\r\nb\r\n", "utf8"));
  assert.equal(decoded.bom, true);
  assert.equal(decoded.newline, "\r\n");
  const restored = new TextBuffer(decoded.text, { newline: decoded.newline, bom: decoded.bom });
  assert.equal(restored.serialize(), "\ufeffa\r\nb\r\n");
  assert.throws(() => decodeFile(Buffer.from([0x61, 0x00, 0x62])), /binary data/);
});

test("paste input drops control characters and keeps tabs and newlines", () => {
  assert.equal(sanitizeInput("a\u0000b\rc\td\ne"), "ab\nc\td\ne");
  assert.equal(normalizeNewlines("a\r\nb\rc"), "a\nb\nc");
});

test("isCodeText separates source from prose", () => {
  assert.equal(isCodeText("int main(void) { return 0; }"), true);
  assert.equal(isCodeText("A sentence about reading."), false);
});

test("selectAll then Escape clears the selection", () => {
  const buffer = new TextBuffer("a\nb");
  buffer.selectAll();
  assert.equal(buffer.selectedText(), "a\nb");
  assert.equal(buffer.clearSelection(), true);
  assert.equal(buffer.hasSelection(), false);
});
test("angle pairs belong to includes, not comparisons, streams or comments", () => {
  const buffer = new TextBuffer("");
  const type = (text) => { for (const c of text) buffer.typeChar(c, { isCode: true }); };
  type("#include <");
  assert.equal(buffer.lines[0], "#include <>");
  buffer.deletePair();
  assert.equal(buffer.lines[0], "#include ");
  type("<bits/stdc++.h> //中文注释(");
  assert.equal(buffer.lines[0], "#include <bits/stdc++.h> //中文注释(");
  buffer.insertNewline();
  type("cout << a < b");
  assert.equal(buffer.lines[1], "cout << a < b");
});
