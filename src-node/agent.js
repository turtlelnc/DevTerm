// Codex agent backend for the sidebar: resolve the binary, build its argv and
// stream one turn of output into a transcript. No TTY, no PTY.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, statSync } from "node:fs";
import { delimiter, dirname, join } from "node:path";
import { preferencesPath } from "./config.js";

export const MISSING_BINARY = "codex-cpp was not found. Set DEVTERM_CODEX or install it, then run chat again.";

const NAMES = process.platform === "win32" ? ["codex-cpp.exe", "codex-cpp.cmd", "codex-cpp"] : ["codex-cpp"];

function isExecutableFile(path) {
  try {
    return Boolean(path) && existsSync(path) && statSync(path).isFile();
  } catch {
    return false;
  }
}

function searchPath(name, env) {
  const folders = String(env.PATH || env.Path || "").split(delimiter).filter(Boolean);
  for (const folder of folders) {
    const candidate = join(folder, name);
    if (isExecutableFile(candidate)) return candidate;
  }
  return null;
}

/** DEVTERM_CODEX, then next to the running node binary, then PATH. */
export function resolveCodex({ env = process.env, execPath = process.execPath } = {}) {
  const override = env.DEVTERM_CODEX;
  if (override && isExecutableFile(override)) return override;
  const folder = execPath ? dirname(execPath) : "";
  const bundled = folder ? join(folder, "agents") : "";
  for (const name of NAMES) {
    for (const place of [bundled, folder]) {
      const candidate = place ? join(place, name) : "";
      if (isExecutableFile(candidate)) return candidate;
    }
  }
  for (const name of NAMES) {
    const candidate = searchPath(name, env);
    if (candidate) return candidate;
  }
  return null;
}

/** DevTerm's own journal folder, so agent runs never litter the project. */
export function sessionDir({ env = process.env, platform = process.platform } = {}) {
  const folder = join(dirname(preferencesPath(env, platform)), "agent");
  try {
    mkdirSync(folder, { recursive: true });
    return folder;
  } catch {
    return null;
  }
}

function journalArgs(folder) {
  return folder ? ["--session-dir", String(folder)] : [];
}

/** The argv the sidebar and the full-screen TUI both use. */
export function buildArgv({ binary, root, prompt, journal = undefined } = {}) {
  const folder = journal === undefined ? sessionDir() : journal;
  return ["--ui", "plain", "--root", String(root ?? ""), ...journalArgs(folder), String(prompt ?? "")];
}

/** Data the editor needs to hand the terminal to the codex-cpp TUI. */
export function launchAgentTui({ binary, root, journal = undefined } = {}) {
  if (!binary) return null;
  const folder = journal === undefined ? sessionDir() : journal;
  return { binary, root: String(root ?? ""), argv: ["--ui", "tui", "--root", String(root ?? ""), ...journalArgs(folder)] };
}

let counter = 0;

/** One agent turn: spawns codex-cpp, streams lines into `transcript`. */
export class AgentSession {
  constructor({ binary, root, env = process.env, onUpdate = null } = {}) {
    this.binary = binary || null;
    this.root = String(root ?? process.cwd());
    this.env = env;
    this.onUpdate = onUpdate;
    this.child = null;
    this.busy = false;
    this.closed = false;
    this.transcript = [];
    this.remainder = "";
  }

  push(kind, text) {
    if (!text) return;
    this.transcript.push({ id: (counter += 1), kind, text });
    if (this.onUpdate) this.onUpdate(this);
  }

  /** Run one turn. Resolves with the exit code once the child finishes. */
  start(prompt) {
    if (this.closed) return Promise.resolve(null);
    if (this.busy) return Promise.resolve(null);
    this.push("prompt", String(prompt ?? ""));
    if (!this.binary) {
      this.push("error", MISSING_BINARY);
      return Promise.resolve(null);
    }
    const argv = buildArgv({ binary: this.binary, root: this.root, prompt });
    this.busy = true;
    this.remainder = "";
    this.emit();
    return new Promise((resolve) => {
      let child;
      try {
        child = spawn(this.binary, argv, {
          cwd: this.root,
          env: this.env,
          windowsHide: true,
          stdio: ["ignore", "pipe", "pipe"],
        });
      } catch {
        this.busy = false;
        this.push("error", MISSING_BINARY);
        resolve(null);
        return;
      }
      this.child = child;
      const finish = (code) => {
        if (this.child === child) {
          this.busy = false;
          this.child = null;
        }
        this.flushRemainder();
        this.push(code ? "error" : "success", code ? `codex-cpp exited with code ${code}.` : "");
        this.emit();
        resolve(code);
      };
      child.on("error", () => {
        this.push("error", MISSING_BINARY);
        finish(null);
      });
      child.stdout?.setEncoding?.("utf8");
      child.stderr?.setEncoding?.("utf8");
      child.stdout?.on("data", (chunk) => this.consume(chunk, "text"));
      child.stderr?.on("data", (chunk) => this.consume(chunk, "tool"));
      child.on("close", (code) => finish(code));
    });
  }

  consume(chunk, kind) {
    const body = this.remainder + String(chunk ?? "");
    const parts = body.split(/\r?\n/);
    this.remainder = parts.pop() ?? "";
    for (const line of parts) {
      const text = line.trim();
      if (!text) continue;
      this.push(classify(text, kind), text);
    }
    this.emit();
  }

  flushRemainder() {
    const text = this.remainder.trim();
    this.remainder = "";
    if (text) this.push("text", text);
  }

  emit() {
    if (this.onUpdate) this.onUpdate(this);
  }

  cancel() {
    if (!this.child) return false;
    try {
      this.child.kill();
    } catch {
      return false;
    }
    this.push("tool", "Cancelled");
    this.busy = false;
    this.child = null;
    return true;
  }

  close() {
    this.closed = true;
    this.cancel();
    this.transcript = [];
  }
}

/** Transcript styling hint for one output line. */
function classify(text, fallback) {
  if (/^(error|failed|fatal)\b/i.test(text)) return "error";
  if (/^(ok|done|success)\b/i.test(text)) return "success";
  if (/^(\$|>|---|step|tool\b|running\b)/i.test(text)) return "tool";
  return fallback;
}
