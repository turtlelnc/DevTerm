// Text buffer with selection, auto-indent, bracket pairing and an undo stack.

const HEADER_START = /^\s*#\s*include(?:_next)?\s*$/;
const HEADER_BODY = /^\s*#\s*include(?:_next)?\s*<[^<>]*$/;
const PAIRS = { "(": ")", "[": "]", "{": "}", '"': '"', "'": "'" };
const CLOSERS = new Set(Object.values(PAIRS));
const TYPE_DEFINITION = /\s*(?:class|struct|union|enum(?:\s+(?:class|struct))?)\s+[A-Za-z_]\w*(?:\s+final)?(?:\s*:(?!:)[^;{}()]+)?\s*/;
const WORD = /[A-Za-z0-9_]/;
const OPENERS = /[([{]/g;
const CLOSERS_RE = /[)\]}]/g;
const COMMENT_OR_STRING = /\/\/.*$|\/\*.*?(?:\*\/|$)|"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?/g;
const MAX_HISTORY = 400;
const DEFAULT_INDENT = 4;

export function normalizeNewlines(text) {
  return String(text ?? "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
}

/** Characters that may enter a buffer: tabs, newlines and printable text only. */
export function sanitizeInput(text) {
  let out = "";
  for (const char of normalizeNewlines(text)) {
    if (char === "\n" || char === "\t") {
      out += char;
      continue;
    }
    const code = char.codePointAt(0) ?? 0;
    if (code < 32 || code === 127) continue;
    if (code >= 0x80 && code < 0xa0) continue;
    out += char;
  }
  return out;
}

/** Whether `text` reads as source code rather than prose. */
export function isCodeText(text) {
  const body = (text.includes("\n") ? text.split("\n", 1)[0] : text).trim();
  if (!body) return false;
  let structural = 0;
  for (const char of body) {
    if ("{}()[];".includes(char)) structural += 1;
  }
  if (structural >= 2) return true;
  return /(^|\s)(#\s*include|int|void|char|float|double|struct|class|const|static|return|if|for|while)\s[\w*&:<>]/.test(body);
}

export class TextBuffer {
  constructor(text = "", { path = "", newline = "\n", bom = false } = {}) {
    this.lines = [""];
    this.row = 0;
    this.col = 0;
    this.top = 0;
    this.left = 0;
    this.anchor = null;
    this.path = path;
    this.newline = newline === "\r\n" ? "\r\n" : "\n";
    this.bom = Boolean(bom);
    this.dirty = false;
    this.undoStack = [];
    this.redoStack = [];
    this.changeStart = null;
    this.indentWidth = DEFAULT_INDENT;
    if (text) this.fromText(text);
  }

  get lineCount() {
    return this.lines.length;
  }

  get text() {
    return this.lines.join("\n");
  }

  toText() {
    return this.lines.join(this.newline);
  }

  serialize() {
    return (this.bom ? "\ufeff" : "") + this.lines.join(this.newline);
  }

  fromText(text) {
    const normal = normalizeNewlines(text);
    this.lines = normal.split("\n");
    if (!this.lines.length) this.lines = [""];
    this.row = 0;
    this.col = 0;
    this.top = 0;
    this.left = 0;
    this.anchor = null;
    this.dirty = false;
    this.undoStack = [];
    this.redoStack = [];
    return this;
  }

  snapshot() {
    return { lines: this.lines.slice(), row: this.row, col: this.col, anchor: this.anchor, dirty: this.dirty };
  }

  restore(state) {
    this.lines = state.lines.slice();
    this.row = state.row;
    this.col = state.col;
    this.anchor = state.anchor ? [state.anchor[0], state.anchor[1]] : null;
    this.dirty = state.dirty;
  }

  /** Begin a coalesced change; everything until endChange() undoes in one step. */
  beginChange() {
    if (this.changeStart) return;
    this.changeStart = this.snapshot();
  }

  endChange() {
    if (!this.changeStart) return;
    const before = this.changeStart;
    this.changeStart = null;
    if (before.lines.join("\n") === this.lines.join("\n") && before.row === this.row && before.col === this.col) return;
    this.undoStack.push(before);
    if (this.undoStack.length > MAX_HISTORY) this.undoStack.shift();
    this.redoStack = [];
  }

  pushUndo() {
    this.beginChange();
    this.endChange();
  }

  undo() {
    if (!this.undoStack.length) return false;
    this.redoStack.push(this.snapshot());
    this.restore(this.undoStack.pop());
    return true;
  }

  redo() {
    if (!this.redoStack.length) return false;
    this.undoStack.push(this.snapshot());
    this.restore(this.redoStack.pop());
    return true;
  }

  clamp() {
    this.row = Math.max(0, Math.min(this.lines.length - 1, this.row));
    this.col = Math.max(0, Math.min(this.lines[this.row].length, this.col));
  }

  hasSelection() {
    return this.anchor !== null && (this.anchor[0] !== this.row || this.anchor[1] !== this.col);
  }

  /** Selection as {start, end} in document order. */
  selection() {
    if (!this.hasSelection()) return null;
    if (!Array.isArray(this.anchor)) return null;
    const aRow = this.anchor[0];
    const aCol = this.anchor[1];
    if (aRow < this.row || (aRow === this.row && aCol <= this.col)) return { start: [aRow, aCol], end: [this.row, this.col] };
    return { start: [this.row, this.col], end: [aRow, aCol] };
  }

  selectedText() {
    const range = this.selection();
    if (!range) return this.lines[this.row] + "\n";
    const { start, end } = range;
    if (start[0] === end[0]) return this.lines[start[0]].slice(start[1], end[1]);
    const parts = [this.lines[start[0]].slice(start[1])];
    for (let row = start[0] + 1; row < end[0]; row += 1) parts.push(this.lines[row]);
    parts.push(this.lines[end[0]].slice(0, end[1]));
    return parts.join("\n");
  }

  deleteSelection() {
    const range = this.selection();
    if (!range) return false;
    const { start, end } = range;
    const head = this.lines[start[0]].slice(0, start[1]);
    const tail = this.lines[end[0]].slice(end[1]);
    this.lines.splice(start[0], end[0] - start[0] + 1, head + tail);
    this.row = start[0];
    this.col = start[1];
    this.anchor = null;
    this.dirty = true;
    return true;
  }

  clearSelection() {
    if (this.anchor) {
      this.anchor = null;
      return true;
    }
    return false;
  }

  selectAll() {
    this.anchor = [0, 0];
    this.row = this.lines.length - 1;
    this.col = this.lines[this.row].length;
  }

  /** Insert plain text at the cursor, replacing any selection. */
  insert(text) {
    const body = sanitizeInput(text);
    if (!body) return false;
    this.beginChange();
    this.deleteSelection();
    const pieces = body.split("\n");
    const line = this.lines[this.row];
    const head = line.slice(0, this.col);
    const tail = line.slice(this.col);
    if (pieces.length === 1) {
      this.lines[this.row] = head + pieces[0] + tail;
      this.col += pieces[0].length;
    } else {
      const block = [head + pieces[0], ...pieces.slice(1, -1), pieces[pieces.length - 1] + tail];
      this.lines.splice(this.row, 1, ...block);
      this.row += pieces.length - 1;
      this.col = pieces[pieces.length - 1].length;
    }
    this.dirty = true;
    this.endChange();
    return true;
  }

  /** Insert lines as raw lines (used by fromText-style callers and tests). */
  insertLines(row, lines) {
    this.lines.splice(row, 0, ...lines);
    this.dirty = true;
  }

  deleteBackward() {
    if (this.hasSelection()) {
      this.beginChange();
      this.deleteSelection();
      this.endChange();
      return true;
    }
    if (this.col === 0 && this.row === 0) return false;
    this.beginChange();
    if (this.col > 0) {
      const line = this.lines[this.row];
      this.lines[this.row] = line.slice(0, this.col - 1) + line.slice(this.col);
      this.col -= 1;
    } else {
      const previous = this.lines[this.row - 1];
      this.lines.splice(this.row - 1, 2, previous + this.lines[this.row]);
      this.row -= 1;
      this.col = previous.length;
    }
    this.dirty = true;
    this.endChange();
    return true;
  }

  deleteForward() {
    if (this.hasSelection()) {
      this.beginChange();
      this.deleteSelection();
      this.endChange();
      return true;
    }
    const line = this.lines[this.row];
    if (this.col >= line.length && this.row + 1 >= this.lines.length) return false;
    this.beginChange();
    if (this.col < line.length) {
      this.lines[this.row] = line.slice(0, this.col) + line.slice(this.col + 1);
    } else {
      this.lines.splice(this.row, 2, line + this.lines[this.row + 1]);
    }
    this.dirty = true;
    this.endChange();
    return true;
  }

  /** Split the line at the cursor, keeping the indentation of the current line. */
  insertNewline({ autoIndent = true, indentWidth = null } = {}) {
    if (Number.isInteger(indentWidth) && indentWidth > 0) this.indentWidth = indentWidth;
    this.beginChange();
    this.deleteSelection();
    const line = this.lines[this.row];
    let indent = "";
    if (autoIndent) {
      indent = (line.match(/^[ \t]*/) || [""])[0];
    }
    const head = line.slice(0, this.col);
    const tail = line.slice(this.col);
    if (autoIndent && opensBlock(head.replace(/[ \t]+$/, "")) && !/^[ \t]*[}\])]/.test(tail)) {
      indent += " ".repeat(Math.max(1, Number(this.indentWidth) || 1));
    }
    this.lines.splice(this.row, 1, head, indent + tail);
    this.row += 1;
    this.col = indent.length;
    this.dirty = true;
    this.endChange();
    return true;
  }

  /** Backspace that also removes a freshly auto-inserted closing bracket. */
  deletePair({ enabled = true } = {}) {
    if (!enabled || this.hasSelection()) return this.deleteBackward();
    const line = this.lines[this.row];
    const previous = line[this.col - 1];
    const next = line[this.col];
    const header = previous === "<" && next === ">" && HEADER_START.test(line.slice(0, this.col - 1));
    if (header || (previous && next && PAIRS[previous] === next && !insideCommentOrString(line, this.col - 1))) {
      this.beginChange();
      let width = 1;
      if (previous === "{" && line.slice(this.col + 1, this.col + 2) === ";") width = 2;
      this.lines[this.row] = line.slice(0, this.col - 1) + line.slice(this.col + width);
      this.col -= 1;
      this.dirty = true;
      this.endChange();
      return true;
    }
    return this.deleteBackward();
  }

  /** Insert a character with C/C++ bracket pairing and type-body completion. */
  typeChar(char, { pairs = true, isCode = false, softTabs = false, indentWidth = 4 } = {}) {
    if (char === "\n" || char === "\r") return this.insertNewline();
    const line = this.lines[this.row];
    const before = line.slice(0, this.col);
    const after = line.slice(this.col);
    const escapedQuote = (char === "'" || char === '"') && (before.length - before.replace(/\\+$/, "").length) % 2 === 1;
    if (pairs && isCode && after.startsWith(char)) {
      if ((char === ">" && HEADER_BODY.test(before)) || (CLOSERS.has(char) && !escapedQuote) || (char === ";" && before.endsWith("}"))) {
        this.beginChange();
        this.deleteSelection();
        this.col += 1;
        this.endChange();
        return true;
      }
    }
    const wraps = after.startsWith(char) && Boolean(PAIRS[char]);
    let closing = "";
    if (pairs && isCode && char === "<" && HEADER_START.test(before) && !after.trim()) {
      closing = ">";
    } else if (pairs && isCode && PAIRS[char] && !escapedQuote
      && (!after || /\s/.test(after[0]) || ")]};,".includes(after[0]) || wraps)
      && (char !== "'" || !before || !/[A-Za-z0-9_]/.test(before[before.length - 1]))
      && !insideCommentOrString(line, this.col)) {
      closing = PAIRS[char];
      if (char === "{" && TYPE_DEFINITION.test(before) && !after.replace(/^\s+/, "").startsWith(";")) closing += ";";
    }
    let insertion = char;
    if (char === "\t" && softTabs) {
      const stop = Math.max(1, indentWidth | 0);
      const visual = expand(before, 4).length;
      insertion = " ".repeat(stop - (visual % stop));
    }
    this.beginChange();
    this.deleteSelection();
    const current = this.lines[this.row];
    const head = current.slice(0, this.col);
    const tail = current.slice(this.col);
    this.lines[this.row] = head + insertion + closing + tail;
    this.col += insertion.length;
    this.dirty = true;
    this.endChange();
    return true;
  }

  wordRangeAt(row, col) {
    const line = this.lines[Math.max(0, Math.min(this.lines.length - 1, row))] ?? "";
    const point = Math.max(0, Math.min(line.length, col));
    let start = point;
    while (start > 0 && WORD.test(line[start - 1])) start -= 1;
    let end = point;
    while (end < line.length && WORD.test(line[end])) end += 1;
    if (start === end) {
      while (start > 0 && !/\s/.test(line[start - 1])) start -= 1;
      while (end < line.length && !/\s/.test(line[end])) end += 1;
    }
    return { start, end };
  }

  lineRangeAt(row) {
    const index = Math.max(0, Math.min(this.lines.length - 1, row));
    return { row: index, start: 0, end: this.lines[index].length };
  }

  /** Move to a position, extending the selection when `extend` is set. */
  moveTo(row, col, { extend = false } = {}) {
    if (extend && !this.anchor) this.anchor = [this.row, this.col];
    if (!extend) this.anchor = null;
    this.row = Math.max(0, Math.min(this.lines.length - 1, row));
    this.col = Math.max(0, Math.min(this.lines[this.row].length, col));
  }
}

export function opensBlock(head) {
  const body = head.replace(COMMENT_OR_STRING, "").trim();
  if (!body) return false;
  const opens = (body.match(OPENERS) || []).length;
  const closes = (body.match(CLOSERS_RE) || []).length;
  if (opens > closes) return true;
  return /\belse\s*$/.test(body);
}

function expand(text, size) {
  let column = 0;
  for (const char of text) {
    if (char === "\t") column += size - (column % size);
    else column += 1;
  }
  return " ".repeat(column);
}

/** True when the line opens a block that should indent the next line. */
function insideCommentOrString(line, col) {
  let quote = null;
  for (let index = 0; index < col; index += 1) {
    const char = line[index];
    if (quote) {
      if (char === "\\") index += 1;
      else if (char === quote) quote = null;
      continue;
    }
    if (char === "/" && line[index + 1] === "/") return true;
    if (char === "/" && line[index + 1] === "*") return true;
    if (char === "'" || char === '"') quote = char;
  }
  return Boolean(quote);
}

/** Detect the newline style and byte-order mark of raw file bytes. */
export function decodeFile(bytes) {
  const buffer = Buffer.isBuffer(bytes) ? bytes : Buffer.from(String(bytes ?? ""));
  const bom = buffer.length >= 3 && buffer[0] === 0xef && buffer[1] === 0xbb && buffer[2] === 0xbf;
  const text = buffer.subarray(bom ? 3 : 0).toString("utf8");
  if (text.includes("\u0000")) throw new Error("This file contains binary data");
  const newline = text.includes("\r\n") ? "\r\n" : "\n";
  return { text: normalizeNewlines(text), newline, bom };
}