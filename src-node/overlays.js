// Overlay components: the command palette, settings, and the single-line prompt
// shown on the hint row. They draw into rows the editor owns.
import { visibleWidth } from "./ansi.js";
import { OPTIONS } from "./config.js";
import { fileBuildOptions, saveFileBuildOptions } from "./build.js";

export const PALETTE_ROWS = 10;

/** Draw the palette overlay; returns the row the cursor should sit on. */
export function drawPalette(screen, palette, { row, col, width }) {
  palette.rows = PALETTE_ROWS;
  palette.ensureVisible();
  const top = Math.max(row, 0);
  const input = `> ${palette.query}`;
  palette.layoutWidth = width;
  screen.put(top, col, width, input, "bold");
  const rows = palette.layout(width);
  rows.forEach((entry, index) => {
    const style = entry.selected ? "reverse bold" : "plain";
    screen.put(top + 2 + index, col, width, entry.text, style);
  });
  for (let index = rows.length; index < PALETTE_ROWS; index += 1) {
    screen.put(top + 2 + index, col, width, "", "plain");
  }
  return { cursor: { row: top, col: Math.min(col + visibleWidth(input), col + width - 1) } };
}

export const SETTINGS_ROWS = () => [
  { id: "compile_flags", label: "Compiler flags", kind: "flags" },
  { id: "link_flags", label: "Linker flags", kind: "flags" },
  ...Object.entries(OPTIONS).map(([id, [label, value]]) => ({ id, label, kind: typeof value === "boolean" ? "toggle" : "number" })),
];

export function settingsValue(id, preferences) {
  const value = preferences[id];
  if (typeof value === "boolean") return value ? "On" : "Off";
  return String(value ?? "");
}

/** Draw the settings list; returns the cursor position. */
export function drawSettings(screen, { row, col, width, height, selected, top, preferences, path }) {
  const rows = SETTINGS_ROWS();
  const visible = Math.max(1, Math.min(rows.length, height));
  rows.slice(top, top + visible).forEach((entry, index) => {
    const current = index + top === selected;
    let text;
    if (entry.kind === "flags") {
      let flags = [];
      try {
        flags = fileBuildOptions(path)[entry.id] || [];
      } catch {
        flags = [];
      }
      text = ` ${entry.label}  [${flags.length ? flags.join(" ") : "none"}]`;
    } else {
      text = ` ${entry.label} [${settingsValue(entry.id, preferences)}]`;
    }
    screen.put(row + index, col, width, text, current ? "reverse bold" : "plain");
  });
  const cursor = { row: row + Math.max(0, Math.min(visible - 1, selected - top)), col };
  return { cursor };
}

/** Persist one settings change; returns the new preferences or null. */
export function applySetting({ id, preferences, value = null, save }) {
  if (typeof preferences[id] === "boolean") {
    const updated = { ...preferences, [id]: !preferences[id] };
    save(updated);
    return updated;
  }
  const number = Number.parseInt(String(value ?? ""), 10);
  if (!Number.isInteger(number) || number < 1 || number > 8) return null;
  const updated = { ...preferences, [id]: number };
  save(updated);
  return updated;
}

export function saveFlags({ path, id, flags }) {
  const options = fileBuildOptions(path);
  options[id] = flags;
  saveFileBuildOptions(path, options);
  return options;
}

/** Parse a flags prompt the way a shell would split it, without running one. */
export function splitFlags(text) {
  const parts = [];
  let current = "";
  let quote = null;
  let started = false;
  for (const char of String(text ?? "")) {
    if (quote) {
      if (char === quote) {
        quote = null;
        continue;
      }
      current += char;
      continue;
    }
    if (char === "'" || char === '"') {
      quote = char;
      started = true;
      continue;
    }
    if (/\s/.test(char)) {
      if (started || current) parts.push(current);
      current = "";
      started = false;
      continue;
    }
    current += char;
    started = true;
  }
  if (started || current) parts.push(current);
  return parts.filter((part) => part !== "");
}
