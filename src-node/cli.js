// Command line surface: flags, one-shot build and run, and the selftest hook.
import { existsSync } from "node:fs";
import { BUILD_ID, VERSION, VERSION_LINE } from "./version.js";

const USAGE = "usage: devterm [file] [reading [path]] [chat [file]] [agent] [palette] [--build FILE] [--run FILE] [--reading PATH] [--selftest] [--no-mouse] [--no-colour]";

/** Bare words that open a screen, matching the Python edition. */
export const COMMANDS = new Set(["reading", "chat", "agent", "palette"]);

export { USAGE, VERSION, BUILD_ID };

/** Parse argv; throws an Error with exitCode 2 on an unknown flag. */
export function parseArgs(argv) {
  const options = {
    file: null, action: null, reading: null, command: null, selftest: false, help: false,
    version: false, mouse: true, colour: true,
  };
  const rest = [];
  for (let index = 0; index < argv.length; index += 1) {
    const arg = String(argv[index]);
    if (arg === "--help" || arg === "-h") options.help = true;
    else if (arg === "--version" || arg === "-v") options.version = true;
    else if (arg === "--selftest") options.selftest = true;
    else if (arg === "--no-mouse") options.mouse = false;
    else if (arg === "--no-colour" || arg === "--no-color") options.colour = false;
    else if (arg === "--build" || arg === "--run") {
      const value = argv[index + 1];
      options.action = arg === "--build" ? "build" : "run";
      if (value !== undefined && !String(value).startsWith("-")) {
        options.file = String(value);
        index += 1;
      }
    } else if (arg === "--reading") {
      const value = argv[index + 1];
      if (value === undefined || String(value).startsWith("-")) throw usageError("--reading needs a path");
      options.reading = String(value);
      index += 1;
    } else if (arg.startsWith("-") && arg !== "-") {
      throw usageError(`unknown option ${arg}`);
    } else {
      rest.push(arg);
    }
  }
  if (rest.length && COMMANDS.has(rest[0]) && !existsSync(rest[0])) {
    options.command = rest.shift();
    if (options.command === "reading") options.reading = rest[0] ?? ".";
    else options.file = rest[0] ?? null;
    rest.length = 0;
  }
  if (!options.file && rest.length) options.file = rest[0];
  if (options.action && !options.file) options.file = "main.cpp";
  return options;
}

function usageError(message) {
  const error = new Error(message);
  error.exitCode = 2;
  return error;
}

export function helpText() {
  return [
    VERSION_LINE,
    "",
    "usage: devterm [file] [options]",
    "",
    "  devterm main.cpp            Edit a file in the full-screen editor",
    "  devterm reading [path]      Read a file or folder: tree plus preview",
    "  devterm chat [file]         Edit with the agent sidebar open",
    "  devterm agent               Hand the terminal to codex.cpp",
    "  devterm palette             Edit with the command palette open",
    "  --build FILE                Compile FILE (or devterm.json) and exit",
    "  --run FILE                  Compile and run FILE, then exit",
    "  --reading PATH              Open PATH in reading mode",
    "  --selftest                  Run the built-in checks without a terminal",
    "  --no-mouse                  Do not report or react to the mouse",
    "  --no-colour                 Draw with attributes only",
    "  --help                      Show this help",
    "  --version                   Show the version",
    "",
    "Inside the editor: Ctrl+O open, Ctrl+S save, Ctrl+B build, Ctrl+R run,",
    "Ctrl+F find, Ctrl+N/Ctrl+P tabs, F6 settings, Ctrl+K commands.",
  ].join("\n");
}

export function versionText() {
  return VERSION_LINE;
}

export async function main(argv = process.argv.slice(2), io = { out: process.stdout, err: process.stderr, env: process.env }) {
  let options;
  try {
    options = parseArgs(argv);
  } catch (error) {
    io.err.write(`devterm: ${error.message}\n${USAGE}\n`);
    return error.exitCode || 2;
  }
  if (options.version) {
    io.out.write(`${versionText()}\n`);
    return 0;
  }
  if (options.help) {
    io.out.write(`${helpText()}\n`);
    return 0;
  }
  if (options.selftest) {
    const { runSelftest } = await import("./selftest.js");
    return runSelftest({ out: io.out, err: io.err });
  }
  if (options.action) {
    const { build, run, BuildError } = await import("./build.js");
    const source = options.file;
    try {
      if (options.action === "run") {
        const result = run(source);
        return result.code;
      }
      const result = build(source);
      io.out.write(`Built ${result.executable}\n`);
      return 0;
    } catch (error) {
      const message = error instanceof BuildError ? error.message : String(error?.message || error);
      io.err.write(`devterm: ${message}\n`);
      return 1;
    }
  }
  if (options.command === "agent") {
    const { MISSING_BINARY, launchAgentTui, resolveCodex } = await import("./agent.js");
    const binary = resolveCodex({ env: io.env });
    if (!binary) {
      io.err.write(`devterm: ${MISSING_BINARY}\n`);
      return 1;
    }
    const { spawnSync } = await import("node:child_process");
    const plan = launchAgentTui({ binary, root: process.cwd() });
    const result = spawnSync(plan.binary, plan.argv, { stdio: "inherit", cwd: process.cwd() });
    return result.status ?? 0;
  }
  const { Editor } = await import("./editor.js");
  const { ReadingState } = await import("./reading.js");
  const path = options.file && existsSync(options.file) ? options.file : options.file;
  const editor = new Editor({ path, argv: options.colour ? [] : ["--no-colour"], env: io.env });
  if (!options.mouse) editor.mouseEnabled = false;
  if (options.reading) {
    editor.reading = new ReadingState(options.reading);
    editor.mode = "reading";
  }
  if (options.command === "chat") editor.openSidebar();
  if (options.command === "palette") editor.openPalette();
  return new Promise((done) => {
    editor.onFinish((code) => done(code));
    editor.start();
  });
}

export { main as runCli };