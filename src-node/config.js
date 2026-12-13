// User editor settings, stored in the same place as the Python edition.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";

export const OPTIONS = {
  line_numbers: ["Line numbers", true],
  completion: ["Show completions while typing", true],
  pairs: ["Pair brackets and quotes", true],
  indent: ["Auto-indent new lines", true],
  indent_width: ["Spaces per indentation level", 4],
  soft_tabs: ["Insert spaces when pressing Tab", false],
  highlight: ["Syntax colors", true],
  mouse: ["Mouse clicks move the cursor", true],
};

export function preferencesPath(env = process.env, platform = process.platform) {
  if (env.XDG_CONFIG_HOME) return join(env.XDG_CONFIG_HOME, "devterm", "editor.json");
  if (platform === "darwin") return join(homedir(), "Library", "Application Support", "devterm", "editor.json");
  if (platform === "win32") return join(env.APPDATA || join(homedir(), "AppData", "Roaming"), "devterm", "editor.json");
  return join(homedir(), ".config", "devterm", "editor.json");
}

/** Saved options merged over defaults, ignoring values of the wrong shape. */
export function load({ env = process.env, platform = process.platform } = {}) {
  let saved = {};
  try {
    const parsed = JSON.parse(readFileSync(preferencesPath(env, platform), "utf8"));
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) saved = parsed;
  } catch {
    saved = {};
  }
  const options = {};
  for (const [name, [, fallback]] of Object.entries(OPTIONS)) {
    const value = Object.hasOwn(saved, name) ? saved[name] : fallback;
    const valid = typeof fallback === "boolean"
      ? typeof value === "boolean"
      : Number.isInteger(value) && value >= 1 && value <= 8;
    options[name] = valid ? value : fallback;
  }
  return options;
}

/** Write options atomically; returns false instead of throwing on IO errors. */
export function save(options, { env = process.env, platform = process.platform } = {}) {
  const path = preferencesPath(env, platform);
  try {
    mkdirSync(dirname(path), { recursive: true });
    const staging = `${path}.${process.pid}.tmp`;
    writeFileSync(staging, `${JSON.stringify(options, null, 2)}\n`, "utf8");
    renameSync(staging, path);
    return true;
  } catch {
    return false;
  }
}

export const DEFAULTS = Object.fromEntries(Object.entries(OPTIONS).map(([name, [, value]]) => [name, value]));
