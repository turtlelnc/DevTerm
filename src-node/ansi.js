// Colour and attribute tokens rendered as SGR sequences. No background colours:
// the terminal theme supplies them.

export const ATTRS = {
  none: "",
  dim: "2",
  bold: "1",
  reverse: "7",
  underline: "4",
};

export const COLOURS = {
  default: "",
  red: "31",
  green: "32",
  yellow: "33",
  blue: "34",
  magenta: "35",
  cyan: "36",
  white: "37",
};

/** Canonical style tokens used across the editor. */
export const STYLE = {
  plain: "",
  dim: "dim",
  bold: "bold",
  reverse: "reverse",
  underline: "underline",
  cyan: "cyan",
  "bold cyan": "bold cyan",
  yellow: "yellow",
  "bold yellow": "bold yellow",
  green: "green",
  "bold green": "bold green",
  red: "red",
  "bold red": "bold red",
  blue: "blue",
  magenta: "magenta",
  "dim bold": "dim bold",
  "bold reverse": "bold reverse",
  "reverse bold": "reverse bold",
};

/** Map a style token to its SGR parameter list, or null when tokens are unusable. */
export function sgrFor(style) {
  const parts = String(style || "").split(" ").filter(Boolean);
  const codes = [];
  for (const part of parts) {
    if (Object.hasOwn(ATTRS, part)) {
      if (ATTRS[part]) codes.push(ATTRS[part]);
      continue;
    }
    if (part === "plain") continue;
    if (Object.hasOwn(COLOURS, part) && COLOURS[part]) {
      codes.push(COLOURS[part]);
      continue;
    }
    if (part === "default") continue;
    throw new Error(`unknown style token: ${part}`);
  }
  return codes;
};

/** The escape sequence that starts `style`, or "" for the plain style. */
export function sgr(style, { colour = true } = {}) {
  if (!style) return "";
  const codes = sgrFor(style).filter((code) => colour || !/^3[0-7]$/.test(code));
  return codes.length ? `\x1b[${codes.join(";")}m` : "";
}

export const RESET = "\x1b[0m";

const COMBINING = /^\p{Mn}|^\p{Me}$/u;
const WIDE = /[\u1100-\u115F\u2E80-\u303E\u3041-\u33FF\u3400-\u4DBF\u4E00-\u9FFF\uA000-\uA4CF\uA960-\uA97F\uAC00-\uD7A3\uF900-\uFAFF\uFE10-\uFE19\uFE30-\uFE6F\uFF00-\uFF60\uFFE0-\uFFE6\u{1F300}-\u{1F64F}\u{1F900}-\u{1F9FF}\u{20000}-\u{3FFFD}]/u;

/** Terminal cells occupied by one code point. */
export function charWidth(char) {
  if (char === "\t") return 1;
  if (COMBINING.test(char)) return 0;
  const code = char.codePointAt(0) ?? 0;
  if (code < 32 || code === 127) return 0;
  return WIDE.test(char) ? 2 : 1;
}

/** Terminal cells occupied by a string, counting wide characters once and marks not at all. */
export function visibleWidth(text) {
  let total = 0;
  for (const char of String(text ?? "")) total += charWidth(char);
  return total;
}

/** Cut or pad `text` to exactly `width` cells, replacing a split wide character with a space. */
export function truncate(text, width) {
  const limit = Math.max(0, width | 0);
  if (limit === 0) return "";
  const source = String(text ?? "");
  let result = "";
  let used = 0;
  for (const char of source) {
    const size = charWidth(char);
    if (size === 0) {
      if (used > 0 && used <= limit) result += char;
      continue;
    }
    if (used + size > limit) return result + " ".repeat(limit - used);
    result += char;
    used += size;
  }
  return result + " ".repeat(limit - used);
}

/** Horizontal slice of a line in cells, keeping tab stops relative to the line start. */
export function slice(text, left, width) {
  const start = Math.max(0, left | 0);
  const limit = Math.max(0, width | 0);
  if (limit === 0) return "";
  let column = 0;
  let result = "";
  for (const char of String(text ?? "")) {
    const size = charWidth(char);
    const end = column + size;
    if (end <= start) {
      column = end;
      continue;
    }
    if (column >= start + limit) break;
    const visible = Math.min(end, start + limit) - Math.max(column, start);
    result += visible === size ? char : " ".repeat(Math.max(0, visible));
    column = end;
  }
  return result + " ".repeat(Math.max(0, limit - visibleWidth(result)));
}

/** Expand tabs to the next multiple of `size` columns. */
export function expandTabs(text, size = 4) {
  const stop = Math.max(1, size | 0);
  let column = 0;
  let result = "";
  for (const char of String(text ?? "")) {
    if (char === "\t") {
      const pad = stop - (column % stop);
      result += " ".repeat(pad);
      column += pad;
      continue;
    }
    result += char;
    column += charWidth(char);
  }
  return result;
}

/** Render one styled line as terminal bytes. */
export function render(spans, { colour = true } = {}) {
  let out = "";
  for (const span of spans) {
    const start = sgr(span.style, { colour });
    if (start) out += start + span.text + RESET;
    else out += span.text;
  }
  return out;
}