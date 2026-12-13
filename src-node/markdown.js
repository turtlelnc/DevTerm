// A small Markdown renderer: returns styled spans per rendered line, never throws.

const WIDTH_LIMIT = 80;
const FENCE = /^\s{0,3}(```+|~~~+)\s*([\w+#.-]*)/;
const HEADING = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
const RULE = /^\s{0,3}([-*_])(?:\s*\1){2,}\s*$/;
const BULLET = /^(\s*)([-*+])\s+(.*)$/;
const ORDERED = /^(\s*)(\d{1,9})[.)]\s+(.*)$/;
const QUOTE = /^\s{0,3}>\s?(.*)$/;
const TABLE_DIVIDER = /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/;
const LINK_DEFINITION = /^\s{0,3}\[([^\]]+)\]:(\s*)(\S+)/;
const INDENTED = /^(    |\t)/;
const RULE_TEXT = "\u2500";

/** Keep the last `rooms` entries of a path: p => Q(q) => p.room === q.room. */
export function renderMarkdown(text, width = WIDTH_LIMIT) {
  const limit = Math.max(8, Math.trunc(width) || WIDTH_LIMIT);
  try {
    return render(String(text ?? ""), limit);
  } catch {
    return String(text ?? "").split("\n").map((line) => [{ text: line, style: "plain" }]);
  }
}

function render(source, width) {
  const lines = source.replace(/\r\n?/g, "\n").replace(/\t/g, "    ").split("\n");
  const references = collectReferences(lines);
  const out = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    const fence = FENCE.exec(line);
    if (fence) {
      index = renderFence(lines, index, fence, out, width);
      continue;
    }
    if (!line.trim()) {
      pushBlank(out);
      index += 1;
      continue;
    }
    const heading = HEADING.exec(line);
    if (heading) {
      const level = Math.min(3, heading[1].length);
      out.push(...wrap(inline(heading[2], references).spans, width, `h${level}`));
      index += 1;
      continue;
    }
    if (RULE.test(line)) {
      out.push([{ text: RULE_TEXT.repeat(Math.min(width, 40)), style: "rule" }]);
      index += 1;
      continue;
    }
    if (QUOTE.test(line)) {
      const body = [];
      while (index < lines.length && QUOTE.test(lines[index])) {
        body.push(QUOTE.exec(lines[index])[1]);
        index += 1;
      }
      const spans = inline(body.join(" ").trim(), references).spans;
      out.push(...wrap(spans, width - 2, "quote", "  "));
      continue;
    }
    if (looksLikeTable(lines, index)) {
      index = renderTable(lines, index, out, width, references);
      continue;
    }
    const bullet = BULLET.exec(line);
    const ordered = bullet ? null : ORDERED.exec(line);
    if (bullet || ordered) {
      index = renderListItem(lines, index, bullet || ordered, Boolean(bullet), out, width, references);
      continue;
    }
    if (INDENTED.test(line)) {
      index = renderIndentedCode(lines, index, out, width);
      continue;
    }
    index = renderParagraph(lines, index, out, width, references);
  }
  return trimBlank(out);
}

function collectReferences(lines) {
  const references = new Map();
  for (const line of lines) {
    const match = LINK_DEFINITION.exec(line);
    if (match) references.set(match[1].toLowerCase(), match[3]);
  }
  return references;
}

function renderFence(lines, index, fence, out, width) {
  const marker = fence[1][0];
  const closing = new RegExp(`^\\s{0,3}${marker}{3,}\\s*$`);
  const language = fence[2] || "";
  if (language) out.push([{ text: language, style: "fenceLang" }]);
  out.push([{ text: RULE_TEXT.repeat(Math.min(width, 40)), style: "fence" }]);
  index += 1;
  while (index < lines.length && !closing.test(lines[index])) {
    out.push(...wrap([{ text: lines[index] || " ", style: "code" }], width, "code", "", false));
    index += 1;
  }
  out.push([{ text: RULE_TEXT.repeat(Math.min(width, 40)), style: "fence" }]);
  return index + 1;
}

function renderIndentedCode(lines, index, out, width) {
  out.push([{ text: RULE_TEXT.repeat(Math.min(width, 40)), style: "fence" }]);
  while (index < lines.length && (INDENTED.test(lines[index]) || !lines[index].trim())) {
    out.push(...wrap([{ text: lines[index].replace(INDENTED, "") || " ", style: "code" }], width, "code", "", false));
    index += 1;
  }
  out.push([{ text: RULE_TEXT.repeat(Math.min(width, 40)), style: "fence" }]);
  return index;
}

function renderListItem(lines, index, match, unordered, out, width, references) {
  const indent = match[1].length;
  const marker = unordered ? "\u2022" : `${match[2]}.`;
  const prefix = " ".repeat(indent) + marker + " ";
  const body = [match[3]];
  index += 1;
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim()) break;
    if (BULLET.test(line) || ORDERED.test(line) || HEADING.test(line) || FENCE.test(line)) break;
    if (!/^\s{2,}/.test(line)) break;
    body.push(line.trim());
    index += 1;
  }
  const spans = inline(body.join(" "), references).spans;
  const hanging = " ".repeat(prefix.length);
  const wrapped = wrap(spans, width, "", hanging);
  out.push([{ text: prefix, style: "bullet" }, ...(wrapped[0] || [])]);
  for (const line of wrapped.slice(1)) out.push([{ text: hanging, style: "bullet" }, ...line]);
  return index;
}

function renderParagraph(lines, index, out, width, references) {
  const body = [];
  while (index < lines.length) {
    const line = lines[index];
    if (!line.trim() || HEADING.test(line) || FENCE.test(line) || RULE.test(line) || QUOTE.test(line)) break;
    if (BULLET.test(line) || ORDERED.test(line) || looksLikeTable(lines, index)) break;
    body.push(line.trim());
    index += 1;
  }
  if (!body.length) return index + 1;
  out.push(...wrap(inline(body.join(" "), references).spans, width, ""));
  return index;
}

function looksLikeTable(lines, index) {
  if (index + 1 >= lines.length) return false;
  return lines[index].includes("|") && TABLE_DIVIDER.test(lines[index + 1]);
}

function renderTable(lines, index, out, width, references) {
  const rows = [splitRow(lines[index])];
  const align = splitRow(lines[index + 1]).map((cell) => {
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    if (left && right) return "center";
    return right ? "right" : "left";
  });
  index += 2;
  while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
    rows.push(splitRow(lines[index]));
    index += 1;
  }
  const columns = Math.max(...rows.map((row) => row.length));
  const widths = Array.from({ length: columns }, (_, column) =>
    Math.min(24, Math.max(3, ...rows.map((row) => (row[column] || "").length))));
  const total = widths.reduce((sum, value) => sum + value, 0) + (columns - 1) * 3;
  const scale = total > width ? width / total : 1;
  const fitted = widths.map((value) => Math.max(3, Math.floor(value * scale)));
  rows.forEach((row, rowIndex) => {
    const spans = [];
    for (let column = 0; column < columns; column += 1) {
      const cellWidth = fitted[column];
      const plain = inline(row[column] || "", references).spans.map((span) => span.text).join("").slice(0, cellWidth);
      const text = align[column] === "right" ? plain.padStart(cellWidth) : plain.padEnd(cellWidth);
      spans.push({ text, style: rowIndex === 0 ? "bold" : "plain" });
      if (column < columns - 1) spans.push({ text: " \u2502 ", style: "dim" });
    }
    out.push(spans);
    if (rowIndex === 0) {
      const rule = [];
      for (let column = 0; column < columns; column += 1) {
        rule.push({ text: RULE_TEXT.repeat(fitted[column]), style: "dim" });
        if (column < columns - 1) rule.push({ text: " \u253c ", style: "dim" });
      }
      out.push(rule);
    }
  });
  out.push([]);
  return index;
}

function splitRow(line) {
  const body = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return body.split("|").map((cell) => cell.trim());
}

/** Inline markup: code spans first so their contents stay literal. */
export function inline(text, references = new Map()) {
  const spans = [];
  const source = String(text ?? "");
  const pattern = /(`[^`]*`)|(\*\*[^*]+\*\*|__[^_]+__)|(?<!\w)(\*[^*]+\*|_[^_]+_)(?!\w)|(!?\[([^\]]*)\]\(([^)\s]*)(?:\s+"[^"]*")?\))|(!?\[([^\]]*)\]\[([^\]]*)\])/g;
  let last = 0;
  let match = pattern.exec(source);
  while (match !== null) {
    if (match.index > last) spans.push({ text: source.slice(last, match.index), style: "plain" });
    spans.push(...inlineToken(match, references));
    last = match.index + match[0].length;
    match = pattern.exec(source);
  }
  if (last < source.length) spans.push({ text: source.slice(last), style: "plain" });
  return { spans: tidy(spans.filter((span) => span.text)) };
}

function inlineToken(match, references) {
  const token = match[0];
  if (match[1]) return [{ text: token.slice(1, -1), style: "code" }];
  if (match[2]) return [{ text: token.slice(2, -2), style: "bold" }];
  if (match[3]) return [{ text: token.slice(1, -1), style: "italic" }];
  if (match[4]) {
    const label = match[5];
    const target = match[6];
    return [{ text: target && target !== label ? `${label} (${target})` : label, style: "link" }];
  }
  if (match[7]) {
    const label = match[8];
    const resolved = references.get((match[9] || label).toLowerCase()) || "";
    return [{ text: resolved ? `${label} (${resolved})` : label, style: "link" }];
  }
  return [{ text: token, style: "plain" }];
}

/** Word-wrap styled spans into lines of at most `width` cells. */
export function wrap(spans, width, style, hanging = "", breakLong = true) {
  const limit = Math.max(1, Math.trunc(width) || 1);
  const lines = [];
  let current = [];
  let used = 0;
  const add = (text, spanStyle) => {
    if (text) current.push({ text, style: combine(spanStyle, style) });
  };
  const flush = () => {
    lines.push(current);
    current = [];
    used = 0;
    if (hanging) {
      add(hanging, "plain");
      used = hanging.length;
    }
  };
  for (const span of spans) {
    for (const word of String(span.text).split(/(\s+)/)) {
      if (!word) continue;
      if (/^\s+$/.test(word)) {
        if (used > 0) {
          add(" ", span.style);
          used += 1;
        }
        continue;
      }
      let piece = word;
      while (breakLong && piece.length > limit - used && limit - used > 0) {
        const room = limit - used;
        add(piece.slice(0, room), span.style);
        piece = piece.slice(room);
        flush();
      }
      if (used + piece.length > limit && used > (hanging ? hanging.length : 0)) flush();
      add(piece, span.style);
      used += piece.length;
    }
  }
  if (current.length || !lines.length) lines.push(current);
  return lines;
}

function combine(style, wrapper) {
  const parts = [style, wrapper].filter((value) => value && value !== "plain");
  return parts.length ? [...new Set(parts.flatMap((value) => String(value).split(" ")))].join(" ") : "plain";
}

function tidy(spans) {
  const cleaned = [];
  for (const span of spans) {
    const style = span.style || "plain";
    if (!span.text) continue;
    const previous = cleaned[cleaned.length - 1];
    if (previous && previous.style === style) previous.text += span.text;
    else cleaned.push({ text: span.text, style });
  }
  return cleaned;
}

function pushBlank(out) {
  if (!out.length) return;
  if (out[out.length - 1].length === 0) return;
  out.push([]);
}

function trimBlank(out) {
  while (out.length && out[out.length - 1].length === 0) out.pop();
  while (out.length && out[0].length === 0) out.shift();
  return out.map((line) => (line.length ? line : [{ text: "", style: "plain" }]));
}

export const MARKDOWN_STYLES = [
  "h1", "h2", "h3", "bold", "italic", "code", "link", "quote", "bullet", "rule", "fence", "fenceLang", "table",
];
