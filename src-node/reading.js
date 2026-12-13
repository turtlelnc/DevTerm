// Reading mode: a directory tree on the left, a preview of the selected file
// on the right. Pure model plus the file reads the view needs.
import { readFileSync, readdirSync, statSync } from "node:fs";
import { basename, dirname, extname, isAbsolute, join, resolve } from "node:path";
import { renderMarkdown } from "./markdown.js";

export const MAX_PREVIEW_BYTES = 1024 * 1024;
export const TREE_WIDTH = 28;

const MARKDOWN = new Set([".md", ".markdown", ".mdown", ".mkd"]);
const IMAGES = new Set([".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svg"]);
const TEXT = new Set([
  ".txt", ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".py", ".js", ".mjs", ".ts", ".json",
  ".yml", ".yaml", ".toml", ".ini", ".cfg", ".sh", ".ps1", ".bat", ".cmake", ".mk", ".log", ".csv", ".xml", ".html", ".css",
]);

/** Directories first, then files, each block case-insensitive by name. */
export function listEntries(root, expanded = new Set()) {
  const folders = [];
  const files = [];
  let names = [];
  try {
    names = readdirSync(root, { withFileTypes: true });
  } catch {
    return [];
  }
  for (const entry of names) {
    if (entry.name.startsWith(".")) continue;
    const path = join(root, entry.name);
    let directory = entry.isDirectory();
    if (!directory && entry.isSymbolicLink()) {
      try {
        directory = statSync(path).isDirectory();
      } catch {
        directory = false;
      }
    }
    (directory ? folders : files).push({ name: entry.name, path, directory });
  }
  const order = (left, right) => left.name.toLowerCase().localeCompare(right.name.toLowerCase()) || left.name.localeCompare(right.name);
  folders.sort(order);
  files.sort(order);
  const rows = [];
  walk(folders, 0, expanded, rows);
  walk(files, 0, expanded, rows);
  return rows;
}

function walk(entries, depth, expanded, rows) {
  for (const entry of entries) {
    rows.push({ ...entry, depth });
    if (entry.directory && expanded.has(entry.path)) walk(listEntries(entry.path, expanded).map((child) => ({ ...child, depth: child.depth + depth + 1 })), 0, expanded, rows);
  }
}

/** How a file should be previewed. */
export function previewMode(path) {
  const extension = extname(String(path ?? "")).toLowerCase();
  if (IMAGES.has(extension)) return "image";
  if (MARKDOWN.has(extension)) return "markdown";
  if (TEXT.has(extension)) return "text";
  try {
    const size = statSync(path).size;
    if (size > MAX_PREVIEW_BYTES) return "binary";
    const head = readFileSync(path, { encoding: null }).subarray(0, 4096);
    if (head.includes(0)) return "binary";
    return "text";
  } catch {
    return "binary";
  }
}

/** Preview body: { mode, lines } where lines are {text, style} spans or text rows. */
export function readPreview(path, maxBytes = MAX_PREVIEW_BYTES) {
  let size = 0;
  try {
    size = statSync(path).size;
  } catch (error) {
    return { mode: "missing", lines: [[{ text: `Cannot read ${basename(String(path))}: ${error.code || "missing"}`, style: "dim" }]], title: basename(String(path)) };
  }
  const title = basename(String(path));
  if (size > maxBytes) {
    return { mode: "binary", title, lines: [[{ text: `${title} is ${Math.round(size / 1024)} KiB, larger than the ${Math.round(maxBytes / 1024)} KiB preview limit.`, style: "dim" }]] };
  }
  const mode = previewMode(path);
  if (mode === "image") {
    return { mode, title, lines: [[{ text: `${title} is an image.`, style: "bold" }], [{ text: "The terminal cannot draw it here; open it in your image viewer.", style: "dim" }]] };
  }
  let text = "";
  try {
    text = readFileSync(path, "utf8");
  } catch {
    return { mode: "binary", title, lines: [[{ text: `${title} cannot be read.`, style: "dim" }]] };
  }
  if (text.includes("\u0000")) {
    return { mode: "binary", title, lines: [[{ text: `${title} looks binary, so there is nothing to preview.`, style: "dim" }]] };
  }
  const body = text.replace(/\r\n?/g, "\n");
  if (mode === "markdown") {
    return { mode, title, lines: renderMarkdown(body, 80) };
  }
  return { mode: "text", title, lines: numberLines(body) };
}

function numberLines(body) {
  const rows = body.split("\n");
  const gutter = String(rows.length).length;
  return rows.map((line, index) => [
    { text: `${String(index + 1).padStart(gutter)}  `, style: "dim" },
    { text: line.replace(/\t/g, "    "), style: "text" },
  ]);
}

/** Tree + preview state: cursor, expansion, independent scroll offsets. */
export class ReadingState {
  constructor(root = process.cwd()) {
    this.root = resolve(String(root));
    this.expanded = new Set([this.root]);
    this.cursor = 0;
    this.top = 0;
    this.offset = 0;
    this.preview = null;
    this.focus = "tree";
    this.refresh();
  }

  refresh() {
    this.entries = listEntries(this.root, this.expanded);
    this.cursor = Math.max(0, Math.min(this.cursor, this.entries.length - 1));
    this.ensureCursor();
    this.loadPreview();
  }

  current() {
    return this.entries[this.cursor] || null;
  }

  ensureCursor() {
    if (this.cursor < this.top) this.top = this.cursor;
  }

  loadPreview() {
    const entry = this.current();
    if (!entry || entry.directory) {
      this.preview = entry ? { mode: "directory", title: entry.name, lines: [[{ text: "Select a file to preview it.", style: "dim" }]] } : null;
      this.offset = 0;
      return;
    }
    this.preview = readPreview(entry.path);
    this.offset = 0;
  }

  move(step) {
    if (!this.entries.length) return false;
    this.cursor = Math.max(0, Math.min(this.entries.length - 1, this.cursor + step));
    this.loadPreview();
    return true;
  }

  scroll(step) {
    this.offset = Math.max(0, this.offset + step);
  }

  /** Enter toggles a directory, or opens the file with `onOpen`. */
  activate(onOpen) {
    const entry = this.current();
    if (!entry) return null;
    if (entry.directory) {
      if (this.expanded.has(entry.path)) this.expanded.delete(entry.path);
      else this.expanded.add(entry.path);
      this.refresh();
      return "directory";
    }
    if (onOpen) onOpen(entry.path);
    return "file";
  }

  expand() {
    const entry = this.current();
    if (entry && entry.directory && !this.expanded.has(entry.path)) {
      this.expanded.add(entry.path);
      this.refresh();
      return true;
    }
    return false;
  }

  collapse() {
    const entry = this.current();
    if (entry && entry.directory && this.expanded.has(entry.path)) {
      this.expanded.delete(entry.path);
      this.refresh();
      return true;
    }
    const parent = entry ? dirname(entry.path) : null;
    const index = parent ? this.entries.findIndex((row) => row.path === parent) : -1;
    if (index >= 0) {
      this.cursor = index;
      this.loadPreview();
      return true;
    }
    return false;
  }

  /** Open an arbitrary path: show its folder in the tree and preview it. */
  openPath(path) {
    const target = resolve(isAbsolute(String(path)) ? String(path) : join(process.cwd(), String(path)));
    this.expanded.add(dirname(target));
    this.root = dirname(target);
    this.refresh();
    const index = this.entries.findIndex((entry) => entry.path === target);
    if (index >= 0) {
      this.cursor = index;
      this.loadPreview();
      return true;
    }
    this.preview = readPreview(target);
    this.offset = 0;
    return false;
  }

  /** Rows to draw for the tree, honouring the visible height. */
  visible(height) {
    const limit = Math.max(1, height | 0);
    if (this.cursor < this.top) this.top = this.cursor;
    if (this.cursor >= this.top + limit) this.top = this.cursor - limit + 1;
    this.top = Math.max(0, Math.min(this.top, Math.max(0, this.entries.length - limit)));
    return this.entries.slice(this.top, this.top + limit).map((entry, index) => ({
      ...entry,
      index: this.top + index,
      selected: this.top + index === this.cursor,
    }));
  }
}
