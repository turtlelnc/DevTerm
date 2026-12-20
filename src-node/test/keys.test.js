import test from "node:test";
import assert from "node:assert/strict";
import { KeyDecoder, decode } from "../keys.js";

const names = (input) => decode(input).map((event) => event.name ?? event.type);

test("printable text decodes one event per character", () => {
  assert.deepEqual(names("ab"), ["a", "b"]);
  assert.deepEqual(names("\u4e2d"), ["\u4e2d"]);
});

test("multi-byte UTF-8 survives a byte boundary", () => {
  const decoder = new KeyDecoder();
  const bytes = Buffer.from("\u4e2d\u6587", "utf8");
  for (let index = 0; index < bytes.length; index += 1) decoder.push(bytes.subarray(index, index + 1));
  assert.deepEqual(decoder.drain().length, 0);
  assert.deepEqual(decode("\u4e2d\u6587").map((event) => event.name), ["\u4e2d", "\u6587"]);
});

test("control keys keep their names", () => {
  assert.deepEqual(names("\r"), ["enter"]);
  assert.deepEqual(names("\x7f"), ["backspace"]);
  assert.deepEqual(names("\t"), ["tab"]);
  assert.deepEqual(names("\x1b"), ["escape"]);
  assert.deepEqual(names("\x01"), ["ctrl+a"]);
  assert.deepEqual(names("\x10"), ["ctrl+p"]);
});

test("CSI and SS3 cursor keys decode with modifiers", () => {
  assert.deepEqual(names("\x1b[A"), ["up"]);
  assert.deepEqual(names("\x1bOA"), ["up"]);
  assert.deepEqual(names("\x1b[1;2D"), ["shift+left"]);
  assert.deepEqual(names("\x1b[1;5C"), ["ctrl+right"]);
  assert.deepEqual(names("\x1b[5~"), ["pageup"]);
  assert.deepEqual(names("\x1b[6~"), ["pagedown"]);
  assert.deepEqual(names("\x1b[H"), ["home"]);
  assert.deepEqual(names("\x1b[F"), ["end"]);
  assert.deepEqual(names("\x1b[Z"), ["shift+tab"]);
});

test("modified keys decode in CSI-u and modifyOtherKeys form", () => {
  assert.deepEqual(names("\x1b[112;6u"), ["ctrl+shift+p"]);
  assert.deepEqual(names("\x1b[27;6;112~"), ["ctrl+shift+p"]);
  assert.deepEqual(names("\x1b[99;6u"), ["ctrl+shift+c"]);
});

test("SGR mouse reports press, drag, release and wheels", () => {
  const [press] = decode("\x1b[<0;10;5M");
  assert.deepEqual(press, { type: "mouse", action: "press", x: 10, y: 5, button: 1, shift: false });
  assert.equal(decode("\x1b[<32;11;6M")[0].action, "drag");
  assert.equal(decode("\x1b[<0;11;6m")[0].action, "release");
  assert.equal(decode("\x1b[<64;3;4M")[0].action, "wheel-up");
  assert.equal(decode("\x1b[<66;3;4M")[0].action, "wheel-down");
  assert.equal(decode("\x1b[<64;3;4M")[0].action, "wheel-up");
  assert.equal(decode("\x1b[<68;3;4M")[0].action, "wheel-shift-up");
  assert.equal(decode("\x1b[<69;3;4M")[0].action, "wheel-left");
});

test("bracketed paste arrives as one event", () => {
  const events = decode("\x1b[200~line one\r\nline two\x1b[201~");
  assert.equal(events.length, 1);
  assert.deepEqual(events[0], { type: "paste", text: "line one\r\nline two" });
});

test("paste split across chunks waits for the terminator", () => {
  const decoder = new KeyDecoder();
  assert.deepEqual(decoder.push("\x1b[200~abc"), []);
  assert.deepEqual(decoder.push("def\x1b[201~"), [{ type: "paste", text: "abcdef" }]);
});

test("Windows console sequences decode as arrow keys", () => {
  assert.deepEqual(names("\x1b[1;5H"), ["ctrl+home"]);
  assert.deepEqual(names("\x00H"), ["ctrl+space", "H"]);
  assert.deepEqual(names("\x00K"), ["ctrl+space", "K"]);
});

test("partial escape sequences wait for more input", () => {
  const decoder = new KeyDecoder();
  assert.deepEqual(decoder.push("\x1b["), []);
  assert.deepEqual(decoder.push("A").map((event) => event.name), ["up"]);
});
test("a Chinese comment survives one-byte terminal chunks", () => {
  const decoder = new KeyDecoder();
  const text = "//中文注释";
  const keys = [...Buffer.from(text)].flatMap((byte) => decoder.push(Buffer.from([byte])));
  assert.equal(keys.map((key) => key.name).join(""), text);
});
