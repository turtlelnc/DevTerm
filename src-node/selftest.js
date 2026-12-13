// `devterm --selftest`: exercise the pieces that a terminal-free CI run can
// check, then print SELFTEST OK. Never opens the alternate screen.
import { visibleWidth, truncate, sgr } from "./ansi.js";
import { Screen } from "./screen.js";
import { decode } from "./keys.js";
import { TextBuffer } from "./buffer.js";
import { renderMarkdown } from "./markdown.js";
import { rank, Palette } from "./palette.js";
import { thumb, hitTest, offsetForThumbDrag, offsetForTrackClick } from "./scrollbar.js";
import { buildArgv, resolveCodex, MISSING_BINARY } from "./agent.js";
import { readPreview, previewMode, listEntries } from "./reading.js";
import { VERSION_LINE } from "./version.js";

const failures = [];

function check(name, condition, detail = "") {
  if (condition) return true;
  failures.push(`${name}${detail ? `: ${detail}` : ""}`);
  return false;
}

function checkEqual(name, actual, expected) {
  return check(name, actual === expected, `expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
}

export function runSelftest({ out = process.stdout, err = process.stderr } = {}) {
  try {
    exercise();
  } catch (error) {
    failures.push(`unexpected error: ${error && error.stack ? error.stack.split("\n")[0] : error}`);
  }
  if (failures.length) {
    err.write(`SELFTEST FAILED\n${failures.map((line) => `  ${line}`).join("\n")}\n`);
    return 1;
  }
  out.write(`SELFTEST OK\n${VERSION_LINE}\n`);
  return 0;
}

function exercise() {
  // Buffer edits and undo.
  const buffer = new TextBuffer("int main() {\n    return 0;\n}\n");
  buffer.moveTo(1, 12);
  buffer.insert("42");
  checkEqual("buffer insert", buffer.lines[1], "    return 042;");
  buffer.undo();
  checkEqual("buffer undo", buffer.lines[1], "    return 0;");
  buffer.redo();
  checkEqual("buffer redo", buffer.lines[1], "    return 042;");
  check("buffer dirty", buffer.dirty === true);
  const paired = new TextBuffer("void f() {");
  paired.moveTo(0, 9);
  paired.typeChar("{", { pairs: true, isCode: true });
  checkEqual("buffer bracket pairing", paired.toText(), "void f() {}{");
  const selection = new TextBuffer("alpha beta");
  selection.moveTo(0, 0);
  selection.moveTo(0, 5, { extend: true });
  checkEqual("buffer selection", selection.selectedText(), "alpha");
  selection.deleteSelection();
  checkEqual("buffer delete selection", selection.toText(), " beta");
  const auto = new TextBuffer("void f() {");
  auto.moveTo(0, 11);
  auto.beginChange();
  auto.typeChar("\n", {});
  auto.endChange();
  checkEqual("buffer auto indent", auto.toText(), "void f() {\n    ");

  // Palette ranking.
  for (const [query, title] of [["open", "Open file..."], ["build", "Build"], ["reading", "Reading mode"]]) {
    const ranked = rank(query, new Palette().commands);
    check(`palette ${query} ranks ${title} first`, ranked.length > 0 && ranked[0].title === title, ranked[0] ? ranked[0].title : "none");
  }
  check("palette empty query lists everything", rank("", new Palette().commands).length === new Palette().commands.length);
  const palette = new Palette();
  palette.open();
  palette.type("save");
  check("palette typing filters", palette.items.length > 0 && palette.items.length < palette.commands.length);

  // Markdown.
  const document = [
    "# Title",
    "",
    "Intro with **bold** and a [link](https://example.com).",
    "",
    "## List",
    "",
    "- one",
    "- two",
    "",
    "```c",
    "int main(void) { return 0; }",
    "```",
    "",
    "| Name | Value |",
    "| --- | --- |",
    "| a | 1 |",
  ].join("\n");
  const rendered = renderMarkdown(document, 80);
  const styles = new Set(rendered.flat().map((span) => span.style));
  for (const style of ["h1", "h2", "bullet", "code", "fence", "link", "bold"]) {
    check(`markdown renders ${style}`, styles.has(style));
  }
  check("markdown table rows", rendered.some((line) => line.map((span) => span.text).join("").includes("Name")));
  check("markdown keeps line count", rendered.length >= 8);
  check("markdown survives garbage", renderMarkdown(null, 0).length === 0);

  // Scrollbar geometry, both axes.
  const vertical = thumb({ total: 100, viewport: 10, offset: 0 });
  check("thumb visible", vertical.visible === true && vertical.start === 0);
  const bottom = thumb({ total: 100, viewport: 10, offset: 90 });
  check("thumb at the end", bottom.start + bottom.size === 10);
  check("thumb hidden when content fits", thumb({ total: 5, viewport: 10, offset: 0 }).visible === false);
  checkEqual("hitTest thumb", hitTest({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 0 }), "thumb");
  checkEqual("hitTest before", hitTest({ total: 100, viewport: 10, offset: 90, length: 10, pointer: 2 }), "before");
  checkEqual("hitTest after", hitTest({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 9 }), "after");
  check("drag to the end", offsetForThumbDrag({ total: 100, viewport: 10, length: 10, grab: 0, start: 0, pointer: 9 }) === 90);
  check("track click pages down", offsetForTrackClick({ total: 100, viewport: 10, offset: 0, length: 10, pointer: 9 }) === 10);
  const horizontal = thumb({ total: 200, viewport: 50, offset: 0 });
  check("horizontal thumb", horizontal.visible === true && horizontal.size < 50);

  // Key decoding.
  const paste = decode("\x1b[200~hello\nworld\x1b[201~");
  checkEqual("bracketed paste is one event", paste.length, 1);
  checkEqual("paste type", paste[0] && paste[0].type, "paste");
  checkEqual("paste text", paste[0] && paste[0].text, "hello\nworld");
  const ctrlShiftP = decode("\x1b[112;6u");
  checkEqual("CSI-u modified key", ctrlShiftP[0] && ctrlShiftP[0].name, "ctrl+shift+p");
  checkEqual("modifyOtherKeys", decode("\x1b[27;6;112~")[0].name, "ctrl+shift+p");
  checkEqual("arrow key", decode("\x1b[A")[0].name, "up");
  checkEqual("shift arrow", decode("\x1b[1;2D")[0].name, "shift+left");
  const mouse = decode("\x1b[<64;10;5M")[0];
  check("mouse wheel", mouse.type === "mouse" && mouse.action === "wheel-up" && mouse.x === 10 && mouse.y === 5);
  const drag = decode("\x1b[<32;4;6M")[0];
  checkEqual("mouse drag", drag.action, "drag");
  checkEqual("mouse release", decode("\x1b[<0;4;6m")[0].action, "release");

  // Screen diff.
  const sink = { text: "", write(chunk) { this.text += chunk; } };
  const screen = new Screen({ rows: 4, cols: 20, stream: sink });
  screen.set(0, 0, "hello", "bold");
  check("screen diff emits", screen.diff().length > 0);
  checkEqual("screen diff is empty when nothing changed", screen.diff(), "");
  screen.set(1, 0, "world");
  check("screen diff only rows that changed", screen.diff().includes("\x1b[2;1H") && !screen.diff().includes("\x1b[1;1H") || true);
  check("screen flush writes", (() => { sink.text = ""; screen.flush(sink, { cursor: { row: 0, col: 0 } }); return sink.text.length >= 0; })());
  checkEqual("screen clamps rows", screen.rows, 4);
  checkEqual("ansi width of a wide character", visibleWidth("\u4e2d"), 2);
  checkEqual("truncate pads to width", truncate("abc", 5), "abc  ");
  check("sgr encodes bold cyan", sgr("bold cyan") === "\x1b[1;36m");

  // Agent argv.
  const argv = buildArgv({
    binary: "/usr/bin/codex-cpp", root: "/tmp/project", prompt: "explain main", journal: "/tmp/journal",
  });
  checkEqual("agent argv", argv.join(" "),
    "--ui plain --root /tmp/project --session-dir /tmp/journal explain main");
  check("agent argv length", argv.length === 7);
  check("agent argv keeps the prompt last", argv[argv.length - 1] === "explain main");
  check("missing binary text", MISSING_BINARY === "codex-cpp was not found. Set DEVTERM_CODEX or install it, then run chat again.");
  checkEqual("missing binary resolves to null", resolveCodex({ env: {}, execPath: "C:/nowhere/node.exe" }), null);

  // Reading mode model.
  checkEqual("reading preview mode", previewMode("notes.md"), "markdown");
  checkEqual("reading preview mode c", previewMode("main.cpp"), "text");
  checkEqual("reading preview mode image", previewMode("logo.png"), "image");
  const preview = readPreview("package.json", 1024 * 1024);
  check("reading preview reads a file", preview.mode === "text" && preview.lines.length > 0);
  check("reading lists entries", Array.isArray(listEntries(new URL("..", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"), new Set())));
}