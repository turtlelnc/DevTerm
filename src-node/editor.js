// The DevTerm application: modes, key dispatch, layout and drawing. This is the
// only module that talks to the screen framebuffer and to process.stdin.
import { spawnSync } from "node:child_process";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { basename, join, resolve } from "node:path";
import { expandTabs, slice, visibleWidth } from "./ansi.js";
import { TextBuffer, decodeFile } from "./buffer.js";
import { CODE_FILES, BuildError, build, clearForChild, resumeUi, run, suspendUi } from "./build.js";
import { MISSING_BINARY, AgentSession, launchAgentTui, resolveCodex } from "./agent.js";
import { readClipboard, sanitizePaste, writeClipboard } from "./clipboard.js";
import { load as loadPreferences, save as savePreferences } from "./config.js";
import { KeyDecoder } from "./keys.js";
import { Palette } from "./palette.js";
import { ReadingState, TREE_WIDTH } from "./reading.js";
import { Screen } from "./screen.js";
import { clampOffset, hitTest, offsetForThumbDrag, offsetForTrackClick, thumb } from "./scrollbar.js";
import { clampScroll, drawSidebar, sidebarWidth } from "./sidebar.js";
import { applySetting, drawPalette, drawSettings, saveFlags, SETTINGS_ROWS, splitFlags } from "./overlays.js";
import { lexLine } from "./syntax.js";

const MOUSE_ON = "\x1b[?1000h\x1b[?1002h\x1b[?1006h";
const MOUSE_OFF = "\x1b[?1000l\x1b[?1002l\x1b[?1006l";
const PASTE_ON = "\x1b[?2004h";
const PASTE_OFF = "\x1b[?2004l";
const DOUBLE_CLICK_MS = 420;
const HINT_EDITOR = " ^O Open  ^S Save  ^B Build  ^R Run  ^F Find  ^N/^P Tabs  ^V Paste  ^K Commands  F6 Settings";
const HINT_INSIDE = " Up/Down or Tab move   Enter or click to change   Esc back to the editor";
const HINT_READING = " Up/Down move  Right expand  Left collapse  Enter open  ^O open path  Esc back";
const HINT_SIDEBAR = " Type a prompt and press Enter   ^C Stop   Esc Cancel/Close";

export class Editor {
  constructor({ path = null, input = process.stdin, output = process.stdout, env = process.env, argv = [] } = {}) {
    this.input = input;
    this.output = output;
    this.env = env;
    this.argv = argv;
    this.screen = new Screen({ rows: this.rows(), cols: this.columns(), stream: output, colour: !argv.includes("--no-colour") });
    this.decoder = new KeyDecoder();
    this.preferences = loadPreferences({ env });
    this.mouseEnabled = !argv.includes("--no-mouse") && this.preferences.mouse !== false;
    this.buffers = [];
    this.untitled = 0;
    this.message = "";
    this.mode = "editor";
    this.running = false;
    this.closed = false;
    this.busy = false;
    this.pending = [];
    this.search = { text: "" };
    this.palette = new Palette();
    this.settings = { selected: 0, top: 0 };
    this.prompt = null;
    this.selectionDrag = null;
    this.click = { row: -1, col: -1, at: 0, count: 0 };
    this.rail = null;
    this.sidebar = { open: false, draft: "", scroll: 0, session: null };
    this.reading = null;
    this.finished = null;
    this.drawScheduled = false;
    if (path) this.openPath(path);
    else this.newFile();
  }

  // --- geometry ----------------------------------------------------------

  rows() {
    const rows = Number(this.output?.rows) || Number(this.env.LINES) || 24;
    return Math.max(6, rows);
  }

  columns() {
    const cols = Number(this.output?.columns) || Number(this.env.COLUMNS) || 80;
    return Math.max(20, cols);
  }

  layout() {
    const rows = this.screen.rows;
    const cols = this.screen.cols;
    const sidebar = this.sidebar.open && this.mode === "sidebar" ? sidebarWidth(cols) : 0;
    const textWidth = Math.max(8, cols - sidebar - (sidebar ? 2 : 0));
    const digits = String(this.buffer.buffer.lineCount).length + 2;
    const gutter = this.preferences.line_numbers === false ? 0 : Math.max(4, digits);
    const textRows = Math.max(1, rows - 5);
    const room = Math.max(1, textWidth - gutter - 1);
    return { rows, cols, sidebar, textWidth, gutter, textRows, room };
  }

  editorColumns() {
    return this.layout().textWidth;
  }

  textRows() {
    return this.layout().textRows;
  }

  // --- buffers -----------------------------------------------------------

  get buffer() {
    return this.buffers[0];
  }

  loadBuffer({ path = null, buffer = null } = {}) {
    const entry = { path, buffer: buffer || new TextBuffer("") };
    this.buffers.unshift(entry);
    if (this.buffers.length > 6) this.buffers.length = 6;
    return entry;
  }

  newFile() {
    this.untitled += 1;
    const folder = this.buffer?.path ? resolve(this.buffer.path, "..") : process.cwd();
    this.loadBuffer({ path: join(folder, `Untitled-${this.untitled}.cpp`) });
    this.message = "New file";
    this.syncAgentRoot();
  }

  openPath(path) {
    const expanded = String(path).replace(/^~(?=$|[\\/])/, this.env.HOME || this.env.USERPROFILE || "~");
    const target = resolve(expanded);
    const existing = this.buffers.find((entry) => entry.path === target);
    if (existing) {
      this.buffers = [existing, ...this.buffers.filter((entry) => entry !== existing)];
      this.message = `Opened ${basename(target)}`;
      return true;
    }
    let decoded;
    try {
      decoded = decodeFile(readFileSync(target));
    } catch (error) {
      this.message = `Error: cannot open ${basename(target)} (${error.code || error.message})`;
      return false;
    }
    const buffer = new TextBuffer(decoded.text, { path: target, newline: decoded.newline, bom: decoded.bom });
    this.loadBuffer({ path: target, buffer });
    this.message = buffer.toText() ? "Opened" : "Opened empty file";
    this.syncAgentRoot();
    return true;
  }

  save(path = null) {
    const entry = this.buffer;
    if (path) entry.path = resolve(String(path));
    try {
      writeFileSync(entry.path, entry.buffer.serialize(), "utf8");
      entry.buffer.dirty = false;
      this.message = `Saved ${basename(entry.path)}`;
      this.syncAgentRoot();
      return true;
    } catch (error) {
      this.message = `Error: cannot save ${basename(entry.path)} (${error.code || error.message})`;
      return false;
    }
  }

  syncAgentRoot() {
    if (this.sidebar.session && this.buffer?.path) this.sidebar.session.root = resolve(this.buffer.path, "..");
  }

  cycle(step) {
    if (this.buffers.length < 2) return;
    this.buffers = step > 0
      ? [...this.buffers.slice(1), this.buffers[0]]
      : [this.buffers[this.buffers.length - 1], ...this.buffers.slice(0, -1)];
  }

  async closeTab() {
    if (this.buffers.length === 1) return this.requestQuit();
    const entry = this.buffer;
    if (entry.buffer.dirty) {
      const answer = await this.prompt_("Unsaved changes in " + basename(entry.path) + ". Save? [y/N] ", "");
      if (answer === null) return;
      if (/^y/i.test(answer) && !this.save()) return;
    }
    this.buffers = this.buffers.slice(1);
    this.message = "Closed tab";
  }

  async requestQuit() {
    const dirty = this.buffers.find((entry) => entry.buffer.dirty);
    if (dirty) {
      this.buffers = [dirty, ...this.buffers.filter((entry) => entry !== dirty)];
      const answer = await this.prompt_("Unsaved changes in " + basename(dirty.path) + ". Save? [y/N] ", "");
      if (answer === null) return;
      if (/^y/i.test(answer) && !this.save()) return;
    }
    this.quit(0);
  }

  quit(code = 0) {
    this.running = false;
    this.closed = true;
    this.cleanup();
    if (this.finished) {
      const done = this.finished;
      this.finished = null;
      done(code);
    }
  }
  // --- lifecycle ---------------------------------------------------------

  onFinish(callback) {
    this.finished = callback;
    return this;
  }

  start() {
    this.screen.enterAlternateScreen(this.output);
    if (this.mouseEnabled) this.safeWrite(MOUSE_ON);
    this.safeWrite(PASTE_ON);
    this.running = true;
    this.installHandlers();
    if (this.input && typeof this.input.on === "function") {
      this.input.setRawMode?.(true);
      this.input.setEncoding?.("utf8");
      this.input.resume?.();
      this.input.on("data", (chunk) => this.receive(chunk));
      this.input.on("error", () => this.quit(0));
    }
    this.draw();
    return this;
  }

  installHandlers() {
    this.handlers = {
      sigint: () => this.quit(0),
      sigterm: () => this.quit(0),
      sigwinch: () => this.reshape(),
      uncaught: (error) => {
        this.cleanup();
        this.safeWrite("\nDevTerm stopped after an internal error: " + (error?.message || error) + "\n");
        this.running = false;
        this.closed = true;
        if (this.finished) {
          const done = this.finished;
          this.finished = null;
          done(1);
        }
      },
      unhandled: () => {},
      exit: () => this.cleanup(),
    };
    process.on("SIGINT", this.handlers.sigint);
    process.on("SIGTERM", this.handlers.sigterm);
    process.on("SIGWINCH", this.handlers.sigwinch);
    process.on("uncaughtException", this.handlers.uncaught);
    process.on("unhandledRejection", this.handlers.unhandled);
    process.on("exit", this.handlers.exit);
  }

  cleanup() {
    if (this.cleaned) return;
    this.cleaned = true;
    try {
      if (this.mouseEnabled) this.safeWrite(MOUSE_OFF);
      this.safeWrite(PASTE_OFF);
      this.screen.leaveAlternateScreen(this.output);
      this.input?.setRawMode?.(false);
    } catch {
      // Restoring the terminal must never throw on the way out.
    }
    const events = [["SIGINT", "sigint"], ["SIGTERM", "sigterm"], ["SIGWINCH", "sigwinch"],
      ["uncaughtException", "uncaught"], ["unhandledRejection", "unhandled"], ["exit", "exit"]];
    for (const [event, name] of events) {
      if (this.handlers?.[name]) process.removeListener(event, this.handlers[name]);
    }
    this.handlers = null;
    this.sidebar.session?.close?.();
  }

  safeWrite(text) {
    try {
      this.output?.write?.(text);
    } catch {
      // A closed stdout is not an error the editor can act on.
    }
  }

  receive(chunk) {
    let events;
    try {
      events = this.decoder.push(chunk);
    } catch {
      return;
    }
    this.pending.push(...events);
    this.pump();
  }

  pump() {
    if (this.busy || this.mode === "suspend") return;
    this.busy = true;
    try {
      while (this.pending.length && !this.closed && this.mode !== "suspend") {
        this.handle(this.pending.shift());
      }
    } finally {
      this.busy = false;
    }
    if (!this.closed && this.mode !== "suspend") this.draw();
  }

  reshape() {
    this.screen.resize(this.rows(), this.columns());
    this.draw();
  }

  requestDraw() {
    if (this.drawScheduled) return;
    this.drawScheduled = true;
    setTimeout(() => {
      this.drawScheduled = false;
      this.draw();
    }, 16);
  }

  // --- input routing -----------------------------------------------------

  handle(event) {
    if (event.type === "paste") return this.handlePaste(event.text);
    if (event.type === "mouse") return this.handleMouse(event);
    if (event.type !== "key") return;
    const name = event.name;
    if (this.prompt) return this.handlePromptKey(name);
    if (this.closed) return;
    if (this.mode === "palette") return this.handlePaletteKey(name);
    if (this.mode === "settings") return this.handleSettingsKey(name);
    if (this.mode === "reading") return this.handleReadingKey(name);
    if (this.mode === "sidebar") return this.handleSidebarKey(name);
    return this.handleEditorKey(name);
  }

  handlePaste(text) {
    const body = sanitizePaste(text);
    if (this.prompt) {
      this.prompt.value += body.replace(/\n/g, " ");
      return;
    }
    if (this.mode === "palette") return this.palette.type(body.replace(/\n/g, " "));
    if (this.mode === "sidebar") {
      this.sidebar.draft += body.replace(/\n/g, " ");
      return;
    }
    if (this.mode !== "editor" || !body) return;
    this.buffer.buffer.insert(body);
  }

  prompt_(label, initial = "") {
    if (this.prompt) return Promise.resolve(null);
    this.prompt = { label, value: String(initial ?? "") };
    this.draw();
    return new Promise((done) => {
      this.prompt.done = done;
    });
  }

  handlePromptKey(name) {
    const prompt = this.prompt;
    if (name === "enter") {
      this.prompt = null;
      prompt.done?.(prompt.value);
      return;
    }
    if (name === "escape" || name === "ctrl+c" || name === "ctrl+q") {
      this.prompt = null;
      prompt.done?.(null);
      return;
    }
    if (name === "backspace") {
      prompt.value = prompt.value.slice(0, -1);
      return;
    }
    if (name === "ctrl+u") {
      prompt.value = "";
      return;
    }
    if (name.length === 1 && name >= " ") prompt.value += name;
  }
  // --- editor keys -------------------------------------------------------

  handleEditorKey(name) {
    const entry = this.buffer;
    const buffer = entry.buffer;
    const code = CODE_FILES.has(extnameOf(entry.path));
    switch (name) {
      case "ctrl+q": return void this.requestQuit();
      case "ctrl+s": return void this.save();
      case "ctrl+shift+p": case "f7": case "ctrl+k": return this.openPalette();
      case "ctrl+o": return void this.commandOpen();
      case "ctrl+f": case "f3": return void this.startFind(name === "f3");
      case "ctrl+n": return this.cycle(1);
      case "ctrl+p": return this.cycle(-1);
      case "ctrl+w": return void this.closeTab();
      case "f4": return this.newFile();
      case "f6": return this.openSettings();
      case "f8": return this.openReading();
      case "ctrl+shift+c": return this.openSidebar();
      case "ctrl+b": case "f9": return void this.compile(false);
      case "ctrl+r": case "f5": return void this.compile(true);
      case "ctrl+a": return buffer.selectAll();
      case "ctrl+c": return this.copySelection();
      case "ctrl+x": return this.cutSelection();
      case "ctrl+v": return this.pasteClipboard();
      case "ctrl+z": {
        buffer.undo();
        return;
      }
      case "ctrl+y": {
        buffer.redo();
        return;
      }
      case "escape": {
        buffer.clearSelection();
        return;
      }
      case "enter": {
        buffer.beginChange();
        buffer.insertNewline({ autoIndent: this.preferences.indent, indentWidth: this.preferences.indent_width || 4 });
        buffer.endChange();
        return;
      }
      case "backspace": return void buffer.deletePair({ enabled: this.preferences.pairs && code });
      case "delete": return void buffer.deleteForward();
      case "tab":
      case "space": {
        const char = name === "tab" ? "\t" : " ";
        buffer.typeChar(char, {
          pairs: this.preferences.pairs && code,
          isCode: code,
          softTabs: this.preferences.soft_tabs,
          indentWidth: this.preferences.indent_width || 4,
        });
        return;
      }
      default: break;
    }
    if (this.moveCaret(name, buffer)) return;
    if (name.length === 1 && name >= " ") {
      buffer.typeChar(name, {
        pairs: this.preferences.pairs && code,
        isCode: code,
        softTabs: this.preferences.soft_tabs,
        indentWidth: this.preferences.indent_width || 4,
      });
    }
  }

  moveCaret(name, buffer) {
    const page = Math.max(1, this.textRows() - 1);
    const extend = name.startsWith("shift+");
    const base = extend ? name.slice(6) : name;
    const line = buffer.lines[buffer.row];
    const moves = {
      left: () => (buffer.col > 0 ? [buffer.row, buffer.col - 1] : buffer.row > 0 ? [buffer.row - 1, buffer.lines[buffer.row - 1].length] : null),
      right: () => (buffer.col < line.length ? [buffer.row, buffer.col + 1] : buffer.row + 1 < buffer.lineCount ? [buffer.row + 1, 0] : null),
      up: () => (buffer.row > 0 ? [buffer.row - 1, buffer.col] : null),
      down: () => (buffer.row + 1 < buffer.lineCount ? [buffer.row + 1, buffer.col] : null),
      home: () => [buffer.row, homeColumn(line, buffer.col)],
      end: () => [buffer.row, line.length],
      pageup: () => [Math.max(0, buffer.row - page), buffer.col],
      pagedown: () => [Math.min(buffer.lineCount - 1, buffer.row + page), buffer.col],
    };
    if (!moves[base]) return false;
    const target = moves[base]();
    if (!target) {
      if (extend && !buffer.anchor) buffer.anchor = [buffer.row, buffer.col];
      return true;
    }
    buffer.moveTo(target[0], target[1], { extend });
    return true;
  }

  copySelection() {
    const buffer = this.buffer.buffer;
    const text = buffer.hasSelection() ? buffer.selectedText() : buffer.lines[buffer.row] + "\n";
    const written = writeClipboard(text, { stream: this.output });
    this.message = written ? "Copied " + text.length + " characters" : "Error: no clipboard here. Select and use Ctrl+Shift+V to paste instead.";
  }

  cutSelection() {
    const buffer = this.buffer.buffer;
    if (!buffer.hasSelection()) {
      this.message = "Error: nothing to cut. Select text first.";
      return;
    }
    const text = buffer.selectedText();
    const written = writeClipboard(text, { stream: this.output });
    buffer.beginChange();
    buffer.deleteSelection();
    buffer.endChange();
    this.message = written ? "Cut " + text.length + " characters" : "Cut the selection (no clipboard here)";
  }

  pasteClipboard() {
    const text = readClipboard({ platform: process.platform });
    if (text === null) {
      this.message = "Error: no clipboard here. Paste with your terminal shortcut (Ctrl+Shift+V).";
      return;
    }
    this.handlePaste(text);
  }

  async startFind(again = false) {
    const buffer = this.buffer.buffer;
    if (!again || !this.search.text) {
      const typed = await this.prompt_("Find: ", this.search.text);
      if (typed === null) return;
      this.search.text = typed;
    }
    if (!this.search.text) return;
    if (!findNext(buffer, this.search.text)) this.message = "Error: " + this.search.text + " not found in this file";
  }

  // --- commands ----------------------------------------------------------

  commandNewFile() { this.newFile(); }
  commandSave() { this.save(); }
  commandBuild() { this.compile(false); }
  commandRun() { this.compile(true); }
  commandSettings() { this.openSettings(); }
  commandNextTab() { this.cycle(1); }
  commandPreviousTab() { this.cycle(-1); }
  commandCloseTab() { this.closeTab(); }
  commandReading() { this.openReading(); }
  commandChat() { this.openSidebar(); }
  commandAgent() { this.runAgentTui(); }
  commandQuit() { this.requestQuit(); }
  commandFind() { this.startFind(); }

  async commandOpen() {
    const typed = await this.prompt_("Open path: ", "");
    if (typed === null || !typed.trim()) return;
    this.openPath(typed.trim());
  }

  async commandSaveAs() {
    const typed = await this.prompt_("Save as: ", this.buffer.path || "");
    if (typed === null || !typed.trim()) return;
    this.save(typed.trim());
  }
  // --- overlays ----------------------------------------------------------

  openPalette() {
    this.mode = "palette";
    this.palette.open();
  }

  closeOverlay() {
    this.mode = "editor";
  }

  handlePaletteKey(name) {
    const palette = this.palette;
    if (name === "escape" || name === "ctrl+k" || name === "ctrl+shift+p" || name === "f7") return this.closeOverlay();
    if (name === "enter") {
      const command = palette.current();
      this.closeOverlay();
      if (command) command.run(this);
      return;
    }
    if (name === "up") return palette.move(-1);
    if (name === "down") return palette.move(1);
    if (name === "pageup") return palette.move(-palette.rows);
    if (name === "pagedown") return palette.move(palette.rows);
    if (name === "backspace") return palette.backspace();
    if (name === "ctrl+u") return palette.clear();
    if (name === "space") return palette.type(" ");
    if (name.length === 1 && name > " ") palette.type(name);
  }

  openSettings() {
    this.mode = "settings";
    this.settings = { selected: 0, top: 0 };
  }

  handleSettingsKey(name) {
    const rows = SETTINGS_ROWS();
    if (name === "escape" || name === "f6") return this.closeOverlay();
    if (name === "up" || name === "shift+tab") {
      this.settings.selected = (this.settings.selected - 1 + rows.length) % rows.length;
      return;
    }
    if (name === "down" || name === "tab") {
      this.settings.selected = (this.settings.selected + 1) % rows.length;
      return;
    }
    if (name !== "enter" && name !== "space" && name !== "right") return;
    const row = rows[this.settings.selected];
    if (row.kind === "flags") return void this.editFlags(row);
    if (row.kind === "number") return void this.editNumber(row);
    const updated = applySetting({
      id: row.id,
      preferences: this.preferences,
      save: (next) => savePreferences(next, { env: this.env }),
    });
    if (updated) {
      this.preferences = updated;
      this.mouseEnabled = this.preferences.mouse !== false && !this.argv.includes("--no-mouse");
      this.message = "Settings saved";
    }
  }

  async editNumber(row) {
    const typed = await this.prompt_("Spaces per indentation level (1-8): ", String(this.preferences[row.id]));
    if (typed === null) return;
    const updated = applySetting({
      id: row.id,
      preferences: this.preferences,
      value: typed,
      save: (next) => savePreferences(next, { env: this.env }),
    });
    this.message = updated ? "Settings saved" : "Error: enter a number from 1 to 8";
    if (updated) this.preferences = updated;
  }

  async editFlags(row) {
    const path = this.buffer?.path;
    if (!path || !CODE_FILES.has(extnameOf(path))) {
      this.message = "Error: open a C or C++ file before setting its build flags";
      return;
    }
    const typed = await this.prompt_("Extra " + row.label.toLowerCase() + " (Ctrl+U clears): ", "");
    if (typed === null) return;
    try {
      saveFlags({ path, id: row.id, flags: splitFlags(typed) });
      this.message = "Build settings saved for this file";
    } catch (error) {
      this.message = "Error: " + error.message;
    }
  }

  openReading() {
    this.mode = "reading";
    const root = this.buffer?.path ? resolve(this.buffer.path, "..") : process.cwd();
    if (!this.reading) this.reading = new ReadingState(root);
    else this.reading.refresh();
  }

  handleReadingKey(name) {
    const reading = this.reading;
    if (!reading) return this.closeOverlay();
    if (name === "escape" || name === "f8") return this.closeOverlay();
    if (name === "down") reading.move(1);
    else if (name === "up") reading.move(-1);
    else if (name === "right") reading.expand();
    else if (name === "left") reading.collapse();
    else if (name === "enter") reading.activate(null);
    else if (name === "pagedown") reading.scroll(this.textRows() - 1);
    else if (name === "pageup") reading.scroll(-(this.textRows() - 1));
    else if (name === "ctrl+o") void this.readingOpenPrompt();
  }

  async readingOpenPrompt() {
    const typed = await this.prompt_("Open path: ", "");
    if (typed === null || !typed.trim()) return;
    this.reading.openPath(typed.trim());
  }

  openSidebar() {
    this.mode = "sidebar";
    this.sidebar.open = true;
    if (this.sidebar.session) return;
    const binary = resolveCodex({ env: this.env });
    this.sidebar.session = new AgentSession({
      binary,
      root: this.buffer?.path ? resolve(this.buffer.path, "..") : process.cwd(),
      env: this.env,
      onUpdate: () => {
        this.sidebar.scroll = Infinity;
        this.requestDraw();
      },
    });
    if (!binary) this.sidebar.session.push("error", MISSING_BINARY);
  }

  closeSidebar() {
    this.sidebar.open = false;
    this.mode = "editor";
  }

  handleSidebarKey(name) {
    const session = this.sidebar.session;
    if (name === "ctrl+v") return this.pasteClipboard();
    if (name === "ctrl+c") return session?.cancel();
    if (name === "ctrl+shift+c") return this.closeSidebar();
    if (name === "escape") {
      if (session?.busy) return void session.cancel();
      return this.closeSidebar();
    }
    if (name === "enter") {
      if (session?.busy) return;
      const prompt = this.sidebar.draft.trim();
      this.sidebar.draft = "";
      if (!prompt) return;
      session?.start(prompt);
      this.sidebar.scroll = Infinity;
      return;
    }
    if (name === "backspace") {
      this.sidebar.draft = this.sidebar.draft.slice(0, -1);
      return;
    }
    if (name === "pageup" || name === "pagedown") {
      this.sidebar.scroll = Math.max(0, (Number.isFinite(this.sidebar.scroll) ? this.sidebar.scroll : 0) + (name === "pageup" ? -5 : 5));
      return;
    }
    if (name === "space") {
      this.sidebar.draft += " ";
      return;
    }
    if (name.length === 1 && name > " ") this.sidebar.draft += name;
  }
  // --- build, run, agent TUI ---------------------------------------------

  async compile(execute) {
    const entry = this.buffer;
    if (!entry?.path || !CODE_FILES.has(extnameOf(entry.path))) {
      this.message = "Error: open a C or C++ source file to build";
      return;
    }
    if (entry.buffer.dirty || !existsSync(entry.path)) {
      if (!this.save()) return;
    }
    this.mode = "suspend";
    this.draw();
    this.leaveTerminal();
    try {
      if (execute) {
        const result = run(entry.path);
        this.message = "Program exited with code " + result.code;
        this.safeWrite("\nProgram exited with code " + result.code + "\n");
      } else {
        const result = build(entry.path);
        this.message = "Build succeeded: " + result.executable;
        this.safeWrite("Built " + result.executable + "\n");
      }
    } catch (error) {
      const reason = error instanceof BuildError ? error.message : String(error?.message || error);
      this.message = "Error: " + reason;
      this.safeWrite("\n" + reason + "\n");
    }
    await this.waitForEnter();
    this.enterTerminal();
  }

  runAgentTui() {
    const binary = resolveCodex({ env: this.env });
    if (!binary) {
      this.message = "Error: " + MISSING_BINARY;
      return;
    }
    const data = launchAgentTui({ binary, root: this.buffer?.path ? resolve(this.buffer.path, "..") : process.cwd() });
    this.mode = "suspend";
    this.draw();
    this.leaveTerminal();
    try {
      spawnSync(data.binary, data.argv, { cwd: data.root, stdio: "inherit", windowsHide: false });
      this.message = "Agent finished";
    } catch (error) {
      this.message = "Error: " + error.message;
    }
    this.enterTerminal();
  }

  leaveTerminal() {
    suspendUi(this.output);
    try {
      this.input?.setRawMode?.(false);
    } catch {
      // Already detached from a live terminal.
    }
  }

  enterTerminal() {
    resumeUi(this.output);
    try {
      this.input?.setRawMode?.(true);
      this.input?.resume?.();
    } catch {
      // Not a terminal: nothing to reattach.
    }
    this.screen.painted = [];
    this.screen.resize(this.rows(), this.columns());
    this.mode = this.prompt ? "prompt" : this.sidebar.open ? "sidebar" : "editor";
    this.draw();
  }

  waitForEnter() {
    clearForChild(this.output);
    this.safeWrite("\nPress Enter to return to the editor.");
    const input = this.input;
    if (!input || typeof input.on !== "function") return Promise.resolve();
    return new Promise((done) => {
      const onData = (chunk) => {
        if (!/[\r\n]/.test(String(chunk))) return;
        input.removeListener("data", onData);
        done();
      };
      input.on("data", onData);
    });
  }

  // --- mouse -------------------------------------------------------------

  handleMouse(event) {
    const row = (event.y || 1) - 1;
    const col = (event.x || 1) - 1;
    if (event.action.startsWith("wheel")) return this.handleWheel(event, row, col);
    if (this.prompt || this.mode === "palette" || this.mode === "settings") return;
    if (event.action === "release") {
      this.selectionDrag = null;
      this.rail = null;
      return;
    }
    if (this.mode === "reading") return this.handleReadingMouse(event, row, col);
    if (this.mode === "sidebar" && col >= this.editorColumns()) return;
    if (event.action === "press") return this.pressAt(row, col, event);
    if (event.action === "drag") return this.dragAt(row, col);
  }

  pressAt(row, col, event) {
    if (this.grabRail(row, col)) return;
    const layout = this.layout();
    if (row === layout.textRows + 1 && this.horizontalVisible()) {
      const total = widestLine(this.buffer.buffer);
      this.buffer.buffer.left = offsetForTrackClick({
        total, viewport: layout.room, offset: this.buffer.buffer.left, length: layout.room, pointer: col,
      });
      return;
    }
    if (row === this.screen.rows - 1) {
      const target = this.hintTargets().find((item) => col >= item.start && col < item.end);
      if (target) this.handle({ type: "key", name: target.name });
      return;
    }
    if (!this.inTextArea(row, col)) return;
    const buffer = this.buffer.buffer;
    if (!Number.isFinite(buffer.top)) buffer.top = 0;
    const now = Date.now();
    const repeat = this.click.row === row && this.click.col === col && now - this.click.at < DOUBLE_CLICK_MS;
    this.click = { row, col, at: now, count: repeat ? this.click.count + 1 : 1 };
    const spot = this.textPosition(row, col);
    if (event.shift) {
      buffer.moveTo(spot.row, spot.col, { extend: true });
    } else if (this.click.count >= 3) {
      const range = buffer.lineRangeAt(spot.row);
      buffer.anchor = [range.row, range.start];
      buffer.moveTo(range.row, range.end, { extend: true });
    } else if (this.click.count === 2) {
      const range = buffer.wordRangeAt(spot.row, spot.col);
      buffer.anchor = [spot.row, range.start];
      buffer.moveTo(spot.row, range.end, { extend: true });
    } else {
      buffer.anchor = null;
      buffer.moveTo(spot.row, spot.col);
    }
    this.selectionDrag = true;
  }

  dragAt(row, col) {
    const layout = this.layout();
    const buffer = this.buffer.buffer;
    if (this.rail?.kind === "vertical") {
      buffer.top = offsetForThumbDrag({
        total: buffer.lineCount, viewport: layout.textRows, length: layout.textRows,
        grab: this.rail.grab, start: this.rail.start, pointer: row - 1,
      });
      return;
    }
    if (this.rail?.kind === "horizontal") {
      buffer.left = offsetForThumbDrag({
        total: widestLine(buffer), viewport: layout.room, length: layout.room,
        grab: this.rail.grab, start: this.rail.start, pointer: col,
      });
      return;
    }
    if (!this.selectionDrag) return;
    if (!this.inTextArea(row, col)) return;
    if (!Number.isFinite(buffer.top)) buffer.top = 0;
    const spot = this.textPosition(row, col);
    if (!buffer.anchor) buffer.anchor = [buffer.row, buffer.col];
    buffer.moveTo(spot.row, spot.col, { extend: true });
  }

  grabRail(row, col) {
    const layout = this.layout();
    const buffer = this.buffer.buffer;
    if (this.verticalVisible() && col === layout.gutter + layout.room) {
      const geometry = thumb({ total: buffer.lineCount, viewport: layout.textRows, offset: buffer.top });
      const where = hitTest({ total: buffer.lineCount, viewport: layout.textRows, offset: buffer.top, length: layout.textRows, pointer: row - 1 });
      if (where === "thumb") {
        this.rail = { kind: "vertical", grab: row - 1 - geometry.start, start: geometry.start };
        return true;
      }
      if (where === "before" || where === "after") {
        buffer.top = offsetForTrackClick({ total: buffer.lineCount, viewport: layout.textRows, offset: buffer.top, length: layout.textRows, pointer: row - 1 });
        return true;
      }
    }
    if (row === layout.textRows + 1 && this.horizontalVisible()) {
      const total = widestLine(buffer);
      const geometry = thumb({ total, viewport: layout.room, offset: buffer.left });
      const where = hitTest({ total, viewport: layout.room, offset: buffer.left, length: layout.room, pointer: col });
      if (where === "thumb") {
        this.rail = { kind: "horizontal", grab: col - geometry.start, start: geometry.start };
        return true;
      }
      if (where === "before" || where === "after") {
        buffer.left = offsetForTrackClick({ total, viewport: layout.room, offset: buffer.left, length: layout.room, pointer: col });
        return true;
      }
    }
    return false;
  }

  handleWheel(event, row, col) {
    const buffer = this.buffer.buffer;
    const sideways = event.action === "wheel-left" || event.action === "wheel-right"
      || event.action === "wheel-shift-up" || event.action === "wheel-shift-down";
    if (sideways) {
      const back = event.action === "wheel-left" || event.action === "wheel-shift-up";
      buffer.left = Math.max(0, buffer.left + (back ? -4 : 4));
      return;
    }
    if (this.mode === "sidebar" && col >= this.editorColumns()) {
      this.sidebar.scroll = Math.max(0, this.sidebar.scroll + (event.action === "wheel-up" ? -3 : 3));
      return;
    }
    const step = event.action === "wheel-up" ? -3 : 3;
    buffer.top = clampOffset(buffer.top + step, buffer.lineCount, this.textRows());
    void row;
  }

  handleReadingMouse(event, row, col) {
    const reading = this.reading;
    if (!reading || event.action !== "press") return;
    const treeWidth = Math.min(TREE_WIDTH, Math.max(12, this.screen.cols - 24));
    if (col >= treeWidth || row < 1) return;
    const index = reading.top + row - 1;
    if (index >= reading.entries.length) return;
    reading.cursor = index;
    reading.activate(null);
  }

  /** Rows are 0-based: row 0 is the tab bar, the text area starts at row 1. */
  /** Visible rows: 0 is the tab bar, so the text area starts at row 1. */
  inTextArea(row, col) {
    const layout = this.layout();
    const top = Math.max(1, layout.textRows);
    return row >= 1 && row <= top && col >= 0 && col < layout.gutter + layout.room;
  }

  textPosition(row, col) {
    const buffer = this.buffer.buffer;
    const layout = this.layout();
    const top = Number.isFinite(buffer.top) ? buffer.top : 0;
    const line = Math.max(0, Math.min(buffer.lineCount - 1, top + row - 1));
    const target = Math.max(0, (Number.isFinite(buffer.left) ? buffer.left : 0) + col - layout.gutter);
    const text = typeof buffer.lines[line] === "string" ? buffer.lines[line] : "";
    let cells = 0;
    let offset = 0;
    for (const char of text) {
      const width = char === "\t" ? 4 - (cells % 4) : visibleWidth(char);
      if (cells + width > target) break;
      cells += width;
      offset += char.length;
    }
    return { row: line, col: Math.min(offset, text.length) };
  }

  hintTargets() {
    const targets = [];
    let column = 0;
    const add = (label, name) => {
      targets.push({ start: column, end: column + label.length, name });
      column += label.length;
    };
    add(" ^O Open", "ctrl+o");
    add("  ^S Save", "ctrl+s");
    add("  ^B Build", "ctrl+b");
    add("  ^R Run", "ctrl+r");
    add("  ^F Find", "ctrl+f");
    add("  ^N/^P Tabs", "ctrl+n");
    add("  ^V Paste", "ctrl+v");
    add("  ^K Commands", "ctrl+k");
    add("  F6 Settings", "f6");
    return targets;
  }
  // --- drawing -----------------------------------------------------------

  draw() {
    if (this.closed) return;
    const screen = this.screen;
    screen.resize(this.rows(), this.columns());
    screen.clear();
    const layout = this.layout();
    this.drawTabs(layout);
    if (this.mode === "reading") this.drawReading(layout);
    else this.drawText(layout);
    this.drawRails(layout);
    this.drawStatus(layout);
    this.drawHints(layout);
    let cursor = this.cursorPosition(layout);
    if (this.mode === "sidebar" && this.sidebar.open) this.drawSidebarPane(layout);
    if (this.mode === "palette") cursor = this.drawPalettePane(layout) || cursor;
    if (this.mode === "settings") cursor = this.drawSettingsPane(layout) || cursor;
    if (this.prompt) cursor = this.drawPromptRow();
    screen.flush(this.output, { cursor });
  }

  drawTabs({ cols }) {
    let column = 0;
    this.buffers.forEach((entry, index) => {
      const name = basename(entry.path) + (entry.buffer.dirty ? "*" : "");
      const label = index === 0 ? " [" + name + "]" : " " + name;
      if (column >= cols) return;
      this.screen.set(0, column, label, index === 0 ? "bold cyan" : "dim");
      column += label.length;
    });
    if (column < cols) this.screen.fill(0, column, cols - column, " ", "dim");
  }

  cursorPosition({ gutter, room }) {
    const buffer = this.buffer.buffer;
    if (this.mode === "reading") return { row: 1, col: 0 };
    const caret = expandTabs(buffer.lines[buffer.row].slice(0, buffer.col));
    if (this.mode === "sidebar" && this.sidebar.open) {
      const width = this.layout().sidebar;
      const offset = Math.min(width - 1, 3 + visibleWidth(this.sidebar.draft));
      return { row: this.screen.rows - 3, col: this.screen.cols - width + offset };
    }
    return {
      row: Math.max(0, Math.min(this.screen.rows - 2, 1 + buffer.row - buffer.top)),
      col: Math.max(0, Math.min(this.screen.cols - 1, gutter + visibleWidth(caret) - buffer.left)),
    };
  }

  drawText({ textRows, gutter, room }) {
    const buffer = this.buffer.buffer;
    const code = CODE_FILES.has(extnameOf(this.buffer.path));
    const coloured = this.preferences.highlight !== false && code;
    const selection = buffer.selection();
    if (!Number.isFinite(buffer.top)) buffer.top = 0;
    for (let index = 0; index < textRows; index += 1) {
      const row = buffer.top + index;
      if (row >= buffer.lineCount) break;
      const y = 1 + index;
      if (gutter) this.screen.put(y, 0, gutter, " " + String(row + 1).padStart(gutter - 2) + "  ", "dim");
      const line = buffer.lines[row];
      const spans = coloured ? lexLine(line) : [{ start: 0, end: line.length, style: "plain" }];
      for (const span of spans) {
        const text = expandTabs(line.slice(span.start, span.end));
        this.paintSpan(y, gutter, room, buffer.left, span.start, text, styleFor(span.style), line);
      }
      if (selection && row >= selection.start[0] && row <= selection.end[0]) {
        this.paintSelection(y, gutter, room, buffer, line, row, selection);
      }
    }
  }

  paintSpan(y, gutter, room, left, offset, text, style, line) {
    let column = offset === 0 ? 0 : visibleWidth(expandTabs(line.slice(0, offset)));
    const start = Math.max(0, left - column);
    const available = room - Math.max(0, column - left);
    const visible = slice(text, start, Math.min(available, visibleWidth(text) - start));
    if (!visible) return;
    this.screen.set(y, gutter + Math.max(0, column - left), visible, style);
  }

  paintSelection(y, gutter, room, buffer, line, row, selection) {
    const from = row === selection.start[0] ? selection.start[1] : 0;
    const to = row === selection.end[0] ? selection.end[1] : line.length;
    const head = expandTabs(line.slice(0, from));
    const body = expandTabs(line.slice(from, to));
    const x = visibleWidth(head);
    const width = visibleWidth(body);
    const visibleLeft = Math.max(0, buffer.left - x);
    const start = gutter + Math.max(0, x - buffer.left);
    const end = Math.min(gutter + room, start + width - visibleLeft);
    if (end <= start) return;
    const text = slice(body, visibleLeft, end - start);
    this.screen.set(y, start, text, "reverse");
  }

  drawReading({ textRows, cols }) {
    const reading = this.reading;
    if (!reading) return;
    const treeWidth = Math.min(TREE_WIDTH, Math.max(12, cols - 24));
    reading.visible(textRows).forEach((entry, index) => {
      const marker = entry.directory ? (reading.expanded.has(entry.path) ? "\u25be" : "\u25b8") : " ";
      const style = entry.selected ? "reverse bold" : entry.directory ? "bold" : "plain";
      this.screen.put(1 + index, 0, treeWidth, " " + marker + " " + entry.name, style);
    });
    this.screen.fill(1, treeWidth, 1, "\u2502", "dim");
    const preview = reading.preview;
    const width = Math.max(4, cols - treeWidth - 2);
    if (!preview) return;
    this.screen.put(1, treeWidth + 2, width, preview.title, "bold");
    const limit = Math.max(0, textRows - 1);
    reading.offset = Math.max(0, Math.min(reading.offset, Math.max(0, preview.lines.length - limit)));
    preview.lines.slice(reading.offset, reading.offset + limit).forEach((spans, index) => {
      let column = treeWidth + 2;
      for (const span of spans) {
        if (column >= cols) break;
        this.screen.set(2 + index, column, span.text, markdownStyle(span.style));
        column += visibleWidth(span.text);
      }
    });
  }

  drawSidebarPane({ cols }) {
    const session = this.sidebar.session;
    if (!session) return;
    const width = this.layout().sidebar;
    const col = cols - width;
    this.screen.fill(1, col - 1, 1, " ", "dim");
    const height = this.screen.rows - 3;
    this.sidebar.scroll = clampScroll(this.sidebar.scroll, session, width, height);
    drawSidebar(this.screen, {
      row: 1, col, width, height, session, draft: this.sidebar.draft, focused: true, scroll: this.sidebar.scroll,
    });
  }

  verticalVisible() {
    return this.buffer.buffer.lineCount > this.layout().textRows;
  }

  horizontalVisible() {
    return widestLine(this.buffer.buffer) > this.layout().room;
  }

  drawRails({ textRows, gutter, room }) {
    const buffer = this.buffer.buffer;
    if (this.verticalVisible()) {
      const geometry = thumb({ total: buffer.lineCount, viewport: textRows, offset: buffer.top });
      for (let index = 0; index < textRows; index += 1) {
        const inside = index >= geometry.start && index < geometry.start + geometry.size;
        this.screen.fill(1 + index, gutter + room, 1, "\u2502", inside ? "reverse bold" : "dim");
      }
    }
    if (this.horizontalVisible()) {
      const geometry = thumb({ total: widestLine(buffer), viewport: room, offset: buffer.left });
      for (let index = 0; index < room; index += 1) {
        const inside = index >= geometry.start && index < geometry.start + geometry.size;
        this.screen.fill(textRows + 1, gutter + index, 1, "\u2500", inside ? "reverse bold" : "dim");
      }
    }
  }

  drawStatus({ cols }) {
    const buffer = this.buffer.buffer;
    const text = " " + (buffer.row + 1) + ":" + (buffer.col + 1) + "  " + this.message;
    this.screen.put(this.screen.rows - 2, 0, cols, text, this.message.startsWith("Error:") ? "red" : "reverse");
  }

  drawHints({ cols }) {
    const hint = this.mode === "settings" ? HINT_INSIDE
      : this.mode === "reading" ? HINT_READING
        : this.mode === "sidebar" ? HINT_SIDEBAR
          : this.mode === "palette" ? HINT_INSIDE : HINT_EDITOR;
    this.screen.put(this.screen.rows - 1, 0, cols, hint, "dim");
  }

  drawPromptRow() {
    const cols = this.screen.cols;
    const text = this.prompt.label + this.prompt.value;
    const width = visibleWidth(text);
    const start = Math.max(0, width - cols + 1);
    this.screen.put(this.screen.rows - 1, 0, cols, text.slice(start), "bold");
    return { row: this.screen.rows - 1, col: Math.min(cols - 1, width - start) };
  }

  drawPalettePane({ textRows, gutter }) {
    const rows = Math.min(this.palette.rows + 2, textRows + 1);
    const top = 1 + Math.max(0, Math.floor((textRows - rows) / 2));
    const width = Math.max(20, Math.min(this.screen.cols - gutter - 4, 60));
    for (let index = 0; index < rows; index += 1) this.screen.fill(top + index, gutter, width, " ", "plain");
    return drawPalette(this.screen, this.palette, { row: top, col: gutter, width }).cursor;
  }

  drawSettingsPane({ textRows, gutter }) {
    const rows = SETTINGS_ROWS();
    const visible = Math.min(rows.length, textRows);
    if (this.settings.selected < this.settings.top) this.settings.top = this.settings.selected;
    if (this.settings.selected >= this.settings.top + visible) this.settings.top = this.settings.selected - visible + 1;
    const width = Math.max(20, Math.min(this.screen.cols - gutter - 2, 60));
    for (let index = 0; index < visible; index += 1) this.screen.fill(1 + index, gutter, width, " ", "plain");
    return drawSettings(this.screen, {
      row: 1, col: gutter, width, height: visible,
      selected: this.settings.selected, top: this.settings.top, preferences: this.preferences, path: this.buffer.path,
    }).cursor;
  }
}

/** Foreground only: the theme supplies backgrounds. */
function styleFor(name) {
  const map = {
    keyword: "cyan", type: "bold cyan", string: "green", comment: "dim", number: "yellow",
    directive: "white", function: "bold green", plain: "plain",
  };
  return map[name] || "plain";
}

function markdownStyle(name) {
  const map = {
    h1: "bold cyan", h2: "bold cyan", h3: "bold", bold: "bold", italic: "italic", code: "yellow",
    link: "underline blue", quote: "dim", bullet: "dim", rule: "dim", fence: "dim", fenceLang: "dim",
    table: "plain", text: "plain", plain: "plain", dim: "dim",
  };
  return map[name] || "plain";
}

function widestLine(buffer) {
  let widest = 0;
  for (const line of buffer.lines) {
    const width = visibleWidth(expandTabs(line));
    if (width > widest) widest = width;
  }
  return widest;
}

function homeColumn(line, col) {
  const content = line.replace(/^[ \t]+/, "");
  const start = content ? line.length - content.length : 0;
  return col === start ? 0 : start;
}

function extnameOf(path) {
  const name = basename(String(path || ""));
  const index = name.lastIndexOf(".");
  return index <= 0 ? "" : name.slice(index);
}

function findNext(buffer, needle) {
  const hay = needle.toLowerCase();
  const total = buffer.lineCount;
  for (let step = 0; step <= total; step += 1) {
    const row = (buffer.row + step) % total;
    const from = step === 0 ? buffer.col + 1 : 0;
    const index = buffer.lines[row].toLowerCase().indexOf(hay, from);
    if (index >= 0) {
      buffer.anchor = null;
      buffer.moveTo(row, index);
      return true;
    }
  }
  return false;
}

export { MOUSE_ON, MOUSE_OFF, PASTE_ON, PASTE_OFF };