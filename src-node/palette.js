// Command registry and fuzzy ranking for the command palette.

const WORD_START = /(^|[\s/._-])$/;

/** Contiguous > word-start > prefix > spread; all candidates beat no match. */
export function score(query, title) {
  const needle = String(query ?? "").toLowerCase().trim();
  const haystack = String(title ?? "").toLowerCase();
  if (!needle) return 1;
  if (haystack === needle) return 1400;
  const direct = haystack.indexOf(needle);
  if (direct === 0) return 1200 - haystack.length;
  if (direct > 0) {
    const before = haystack.slice(0, direct);
    const bonus = WORD_START.test(before) ? 1000 : 800;
    return bonus - direct - haystack.length;
  }
  let position = 0;
  let spread = 0;
  let previous = -2;
  for (const char of needle) {
    if (char === " ") continue;
    const found = haystack.indexOf(char, position);
    if (found < 0) return 0;
    spread += previous >= 0 ? found - previous - 1 : found;
    previous = found;
    position = found + 1;
  }
  return 400 - spread - haystack.length;
}

/** Rank items by score; ties keep the input order so the list never jitters. */
export function rank(query, items) {
  const list = Array.isArray(items) ? items : [];
  const scored = [];
  list.forEach((item, index) => {
    const value = Math.max(score(query, item && (item.title ?? item)), score(query, item && item.id));
    if (value > 0) scored.push({ item, index, value });
  });
  scored.sort((left, right) => right.value - left.value || left.index - right.index);
  return scored.map((entry) => entry.item);
}

export const COMMANDS = [
  { id: "new", title: "New file", keys: "F4", run: (app) => app.commandNewFile() },
  { id: "open", title: "Open file...", keys: "Ctrl+O", run: (app) => app.commandOpen() },
  { id: "save", title: "Save", keys: "Ctrl+S", run: (app) => app.commandSave() },
  { id: "save-as", title: "Save as...", keys: "Ctrl+Shift+S", run: (app) => app.commandSaveAs() },
  { id: "build", title: "Build", keys: "Ctrl+B", run: (app) => app.commandBuild() },
  { id: "run", title: "Run", keys: "Ctrl+R", run: (app) => app.commandRun() },
  { id: "settings", title: "Settings", keys: "F6", run: (app) => app.commandSettings() },
  { id: "find", title: "Find", keys: "Ctrl+F", run: (app) => app.commandFind() },
  { id: "next-tab", title: "Next tab", keys: "Ctrl+N", run: (app) => app.commandNextTab() },
  { id: "previous-tab", title: "Previous tab", keys: "Ctrl+P", run: (app) => app.commandPreviousTab() },
  { id: "close-tab", title: "Close tab", keys: "Ctrl+W", run: (app) => app.commandCloseTab() },
  { id: "reading", title: "Reading mode", keys: "F8", run: (app) => app.commandReading() },
  { id: "chat", title: "Chat with the agent (sidebar)", keys: "Ctrl+Shift+C", run: (app) => app.commandChat() },
  { id: "agent", title: "Agent (codex)", keys: "", run: (app) => app.commandAgent() },
  { id: "quit", title: "Quit", keys: "Ctrl+Q", run: (app) => app.commandQuit() },
];

/** State of the palette overlay: query, filtered rows and the highlighted row. */
export class Palette {
  constructor(commands = COMMANDS) {
    this.commands = commands;
    this.query = "";
    this.items = commands.slice();
    this.selected = 0;
    this.top = 0;
    this.rows = 10;
  }

  open() {
    this.query = "";
    this.refresh();
    this.selected = 0;
    this.top = 0;
  }

  refresh() {
    this.items = rank(this.query, this.commands);
    this.selected = Math.min(this.selected, Math.max(0, this.items.length - 1));
    this.ensureVisible();
  }

  setQuery(query) {
    this.query = String(query ?? "");
    this.selected = 0;
    this.top = 0;
    this.refresh();
  }

  type(text) {
    this.setQuery(this.query + String(text ?? ""));
  }

  backspace() {
    this.setQuery(this.query.slice(0, -1));
  }

  clear() {
    this.setQuery("");
  }

  move(step) {
    if (!this.items.length) return;
    const count = this.items.length;
    this.selected = ((this.selected + step) % count + count) % count;
    this.ensureVisible();
  }

  ensureVisible() {
    if (this.selected < this.top) this.top = this.selected;
    if (this.selected >= this.top + this.rows) this.top = this.selected - this.rows + 1;
    this.top = Math.max(0, Math.min(this.top, Math.max(0, this.items.length - this.rows)));
  }

  visible() {
    return this.items.slice(this.top, this.top + this.rows);
  }

  current() {
    return this.items[this.selected] || null;
  }

  /** Rows to draw: at most `rows` command rows under the query line. */
  layout(width) {
    const counter = "0/0";
    const room = Math.max(8, width - 2 - counter.length - 1);
    return this.visible().map((command, index) => {
      const keys = command.keys ? `${command.keys} ` : "";
      const title = command.title.slice(0, Math.max(1, room - keys.length));
      const pad = Math.max(1, room - title.length - keys.length);
      return {
        row: this.top + index,
        selected: this.top + index === this.selected,
        title,
        keys,
        text: " " + title + " ".repeat(pad) + keys,
      };
    });
  }
}