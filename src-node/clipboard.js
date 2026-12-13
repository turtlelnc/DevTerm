// OS clipboard access with a terminal escape hatch as the last resort. Never
// throws: callers get null when the clipboard is unavailable.
import { spawn, spawnSync } from "node:child_process";

const OSC52_LIMIT = 100_000;

function quietOptions() {
  return { windowsHide: true, stdio: ["ignore", "pipe", "ignore"] };
}

function runText(command, args) {
  const result = spawnSync(command, args, { ...quietOptions(), encoding: "buffer", timeout: 4000 });
  if (result.error || result.status !== 0 || !result.stdout) return null;
  return result.stdout.toString("utf8");
}

/** Read clipboard text, or null when no provider is available. */
export function readClipboard(options = {}) {
  const platform = options.platform || process.platform;
  try {
    if (platform === "win32") {
      const text = runText("powershell", ["-NoProfile", "-NonInteractive", "-Command", "Get-Clipboard -Raw"]);
      if (text !== null) return text.replace(/\r\n/g, "\n");
    } else if (platform === "darwin") {
      const text = runText("pbpaste", []);
      if (text !== null) return text;
    } else {
      for (const [command, args] of [["wl-paste", ["--no-newline"]], ["xclip", ["-selection", "clipboard", "-o"]]]) {
        const text = runText(command, args);
        if (text !== null) return text;
      }
    }
  } catch {
    return null;
  }
  return null;
}

const OSC52_BASE64 = (text) => Buffer.from(text, "utf8").toString("base64");

/** Write clipboard text; falls back to OSC 52. Returns the provider used or null. */
export function writeClipboard(text, options = {}) {
  const body = String(text ?? "");
  const platform = options.platform || process.platform;
  try {
    if (platform === "win32") {
      const escape = body.replace(/'/g, "''");
      const result = spawnSync("powershell", [
        "-NoProfile", "-NonInteractive", "-Command",
        `Set-Clipboard -Value '${escape}'`,
      ], { ...quietOptions(), encoding: "utf8", timeout: 4000 });
      if (!result.error && result.status === 0) return "powershell";
    } else if (platform === "darwin") {
      const result = spawnSync("pbcopy", [], { ...quietOptions(), input: body, encoding: "utf8", timeout: 4000 });
      if (!result.error && result.status === 0) return "pbcopy";
    } else {
      for (const [command, args] of [["wl-copy", []], ["xclip", ["-selection", "clipboard"]]]) {
        const result = spawnSync(command, args, { ...quietOptions(), input: body, encoding: "utf8", timeout: 4000 });
        if (!result.error && result.status === 0) return command;
      }
    }
  } catch {
    // Fall through to OSC 52.
  }
  return options.stream ? osc52(body, options.stream) : null;
}

/** Emit an OSC 52 clipboard write; terminals that do not support it ignore it. */
export function osc52(text, stream) {
  const body = String(text ?? "");
  if (!body || body.length > OSC52_LIMIT || !stream || typeof stream.write !== "function") return null;
  try {
    stream.write(`\x1b]52;c;${OSC52_BASE64(body)}\x07`);
    return "osc52";
  } catch {
    return null;
  }
}

/** Paste sanitiser shared by the editor and the reading mode. */
export function sanitizePaste(text) {
  let out = "";
  const source = String(text ?? "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  for (const char of source) {
    if (char === "\n" || char === "\t") {
      out += char;
      continue;
    }
    const code = char.codePointAt(0) ?? 0;
    if (code < 32 || code === 127) continue;
    out += char;
  }
  return out;
}
