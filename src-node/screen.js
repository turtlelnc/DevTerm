import { sgr, RESET, truncate, visibleWidth } from "./ansi.js";

const ENTER = "\x1b[?1049h\x1b[?25l\x1b[H\x1b[2J";
const LEAVE = "\x1b[?25h\x1b[?1049l";

function safeWrite(stream, text) {
  if (!stream || typeof stream.write !== "function") return false;
  try {
    stream.write(text);
    return true;
  } catch {
    // A closed pipe must never take the editor down with it.
    return false;
  }
}

/** A bounded cell framebuffer that emits only the rows that changed. */
export class Screen {
  constructor({ rows = 24, cols = 80, stream = null, colour = true } = {}) {
    this.stream = stream;
    this.colour = colour;
    this.rows = Math.max(1, rows | 0);
    this.cols = Math.max(1, cols | 0);
    this.cells = [];
    this.painted = [];
    this.alternate = false;
    this.cursorVisible = false;
    this.resize(this.rows, this.cols);
  }

  resize(rows, cols) {
    const height = Math.max(1, rows | 0);
    const width = Math.max(1, cols | 0);
    if (height === this.rows && width === this.cols && this.cells.length) return false;
    this.rows = height;
    this.cols = width;
    this.cells = blank(height, width);
    // Everything on the physical screen is now suspect, so repaint it all.
    this.painted = blank(height, width);
    return true;
  }

  clear(style = null) {
    this.cells = blank(this.rows, this.cols, style);
  }

  set(row, col, text, style = null) {
    if (row < 0 || row >= this.rows || col >= this.cols) return;
    const line = this.cells[row];
    let column = Math.max(0, col | 0);
    for (const char of String(text ?? "")) {
      for (const cell of renderChar(char, column)) {
        if (column >= this.cols) return;
        if (column >= 0) line[column] = cell;
        column += 1;
      }
    }
  }

  /** Write `text` so it occupies exactly `width` cells, then pad with `pad`. */
  put(row, col, width, text, style = null, pad = " ") {
    this.set(row, col, clip(text, width, pad), style);
  }

  fill(row, col, width, char, style = null) {
    const line = this.cells[row];
    if (!line) return;
    const start = Math.max(0, col | 0);
    const end = Math.min(this.cols, start + Math.max(0, width | 0));
    for (let index = start; index < end; index += 1) line[index] = { text: char, style };
  }

  /** Escape sequence diff for the rows that changed. No cursor move. */
  diff() {
    let out = "";
    for (let row = 0; row < this.rows; row += 1) {
      if (sameRow(this.cells[row], this.painted[row])) continue;
      out += `\x1b[${row + 1};1H` + renderRow(this.cells[row], this.colour);
    }
    this.painted = this.cells.map((line) => line.map((cell) => ({ ...cell })));
    return out;
  }

  /** Diff, cursor placement, and one write for the whole frame. */
  flush(stream = this.stream, { cursor = null } = {}) {
    let out = this.diff();
    if (cursor) {
      const row = Math.max(0, Math.min(this.rows - 1, cursor.row));
      const col = Math.max(0, Math.min(this.cols - 1, cursor.col));
      out += `\x1b[${row + 1};${col + 1}H`;
      if (!this.cursorVisible) {
        out += "\x1b[?25h";
        this.cursorVisible = true;
      }
    } else if (this.cursorVisible) {
      out += "\x1b[?25l";
      this.cursorVisible = false;
    }
    if (out) safeWrite(stream, out);
    return out;
  }

  enterAlternateScreen(stream = this.stream) {
    if (this.alternate) return;
    this.alternate = true;
    this.painted = blank(this.rows, this.cols);
    safeWrite(stream, ENTER);
  }

  leaveAlternateScreen(stream = this.stream) {
    if (!this.alternate) return;
    this.alternate = false;
    this.cursorVisible = false;
    this.painted = blank(this.rows, this.cols);
    safeWrite(stream, LEAVE);
  }

  showCursor(stream = this.stream) {
    this.cursorVisible = true;
    safeWrite(stream, "\x1b[?25h");
  }

  hideCursor(stream = this.stream) {
    this.cursorVisible = false;
    safeWrite(stream, "\x1b[?25l");
  }
}

function blank(rows, cols, style = null) {
  return Array.from({ length: rows }, () => Array.from({ length: cols }, () => ({ text: " ", style })));
}

/** One code point becomes one cell, or two when it is East Asian wide. */
function renderChar(char, column) {
  if (char === "\t") return [{ text: " ", style: null }];
  const code = char.codePointAt(0) ?? 0;
  if (code < 32 || code === 127) return [{ text: "\uFFFD", style: null }];
  const size = charCellWidth(char);
  if (size === 0) return [];
  if (size === 1) return [{ text: char, style: null }];
  return [{ text: char, style: null }, { text: "", style: null, wide: true }];
}

function charCellWidth(char) {
  const code = char.codePointAt(0) ?? 0;
  if (code < 32 || code === 127) return 1;
  const width = visibleWidth(char);
  return width === 0 ? 0 : width;
}

function clip(text, width, pad) {
  const limit = Math.max(0, width | 0);
  const body = truncate(text, limit);
  return pad === " " ? body : body.replace(/ +$/, (tail) => (tail.length === limit ? pad.repeat(limit) : tail));
}

function sameRow(left, right) {
  if (!right || left.length !== right.length) return false;
  for (let index = 0; index < left.length; index += 1) {
    const a = left[index];
    const b = right[index];
    if (a.text !== b.text || (a.style || "") !== (b.style || "")) return false;
  }
  return true;
}

function renderRow(line, colour) {
  let out = "";
  let active = null;
  let pendingWide = false;
  for (const cell of line) {
    if (cell.wide) {
      pendingWide = false;
      continue;
    }
    const style = cell.style || "";
    if (style !== active) {
      if (active) out += RESET;
      const start = style ? sgr(style, { colour }) : "";
      if (start) out += start;
      active = style;
    }
    out += cell.text;
    pendingWide = false;
  }
  if (active) out += RESET;
  void pendingWide;
  return out;
}
