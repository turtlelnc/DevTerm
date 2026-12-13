// C/C++ build and run through the system compiler, plus helpers that hand the
// terminal to a child process and take it back afterwards.
import { spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, delimiter, extname, join, resolve } from "node:path";
import { clearScreenDown, cursorTo } from "node:readline";

export const C_SOURCES = new Set([".c"]);
export const CPP_SOURCES = new Set([".C", ".cpp", ".cc", ".cxx"]);
export const HEADERS = new Set([".h", ".hh", ".hpp", ".hxx"]);
export const CODE_FILES = new Set([...C_SOURCES, ...CPP_SOURCES, ...HEADERS]);
export const PROJECT_FILE = "devterm.json";
const PROJECT_FIELDS = new Set(["sources", "name", "c_flags", "cpp_flags", "link_flags"]);
const NAME = /^[\w-]+$/;

export class BuildError extends Error {}

/** Compiler executable for C or C++: the DEVTERM_* override, then PATH, then zig. */
export function resolveCompiler(cpp, env = process.env) {
  const [name, variable] = cpp ? ["g++", "DEVTERM_GXX"] : ["gcc", "DEVTERM_GCC"];
  const override = env[variable];
  if (override) {
    const found = which(override, env);
    if (!found) throw new BuildError(`${variable} must point to a working ${name} executable`);
    return found;
  }
  const found = which(name, env);
  if (found) return found;
  const zig = which("zig", env);
  if (zig) return zig;
  throw new BuildError(`${name} was not found. Install a C/C++ compiler or set ${variable} to its path.`);
}

export function which(name, env = process.env) {
  const folders = String(env.PATH || env.Path || "").split(delimiter).filter(Boolean);
  const names = process.platform === "win32" && !extname(name) ? [`${name}.exe`, name] : [name];
  for (const folder of folders) {
    for (const candidate of names) {
      const path = join(folder, candidate);
      try {
        if (existsSync(path) && statSync(path).isFile()) return path;
      } catch {
        continue;
      }
    }
  }
  return null;
}

/** Compiler command prefix: the GNU driver, or `zig c++||cc`. */
export function driver(cpp, env = process.env) {
  const compiler = resolveCompiler(cpp, env);
  if (basename(compiler).startsWith("zig")) return [compiler, cpp ? "c++" : "cc"];
  return [compiler];
}

export function defaultConfig(source) {
  const stem = basename(String(source)).replace(/\.[^.]+$/, "");
  return {
    name: NAME.test(stem) ? stem : "program",
    sources: [basename(String(source))],
    c_flags: ["-std=c17", "-Wall", "-Wextra", "-g"],
    cpp_flags: ["-std=c++17", "-Wall", "-Wextra", "-g"],
    link_flags: [],
  };
}

export function projectFile(source) {
  let folder = resolve(String(source), "..");
  for (;;) {
    const candidate = join(folder, PROJECT_FILE);
    if (existsSync(candidate)) return candidate;
    const parent = resolve(folder, "..");
    if (parent === folder) break;
    folder = parent;
  }
  return join(resolve(String(source), ".."), PROJECT_FILE);
}

/** Per-file extra flags stored in <dir>/.devterm/<file>.json. */
export function fileOptionsPath(source) {
  const path = resolve(String(source));
  return join(resolve(path, ".."), ".devterm", `${basename(path)}.json`);
}

export function fileBuildOptions(source) {
  const path = fileOptionsPath(source);
  let raw = "";
  try {
    raw = readFileSync(path, "utf8");
  } catch {
    return {};
  }
  let settings;
  try {
    settings = JSON.parse(raw);
  } catch (error) {
    throw new BuildError(`${path}: ${error.message}`);
  }
  if (!settings || typeof settings !== "object" || Array.isArray(settings)) throw new BuildError(`Invalid build settings in ${path}`);
  for (const key of Object.keys(settings)) {
    if (key !== "compile_flags" && key !== "link_flags") throw new BuildError(`Invalid build settings in ${path}`);
    const flags = settings[key];
    if (!Array.isArray(flags) || !flags.every((flag) => typeof flag === "string" && flag && !flag.includes("\u0000"))) {
      throw new BuildError(`Invalid compiler or linker flags in ${path}`);
    }
  }
  return settings;
}

export function saveFileBuildOptions(source, settings) {
  const path = fileOptionsPath(source);
  mkdirSync(resolve(path, ".."), { recursive: true });
  const staging = `${path}.${process.pid}.tmp`;
  writeFileSync(staging, `${JSON.stringify(settings, null, 2)}\n`, "utf8");
  renameSync(staging, path);
}

/** Read and validate a project file (or the defaults for one source file). */
export function readConfig(source) {
  const explicit = basename(String(source)) === PROJECT_FILE;
  const configPath = explicit ? resolve(String(source)) : projectFile(source);
  let root = resolve(String(source), "..");
  let sources = [resolve(String(source))];
  let settings = defaultConfig(source);
  if (existsSync(configPath)) {
    let loaded;
    try {
      loaded = JSON.parse(readFileSync(configPath, "utf8").replace(/^\ufeff/, ""));
    } catch (error) {
      throw new BuildError(`${configPath}: ${error.message}`);
    }
    if (!loaded || typeof loaded !== "object" || Array.isArray(loaded)) throw new BuildError(`${configPath}: expected an object`);
    for (const key of Object.keys(loaded)) {
      if (!PROJECT_FIELDS.has(key)) throw new BuildError(`${configPath}: unknown field ${key}`);
    }
    if (!Array.isArray(loaded.sources) || !loaded.sources.length || !loaded.sources.every((entry) => typeof entry === "string" && entry)) {
      throw new BuildError(`${configPath}: sources must be an array of nonempty strings`);
    }
    const listed = loaded.sources.map((entry) => resolve(configPath, "..", entry));
    const suffix = extname(String(source));
    if (explicit || HEADERS.has(suffix) || listed.includes(sources[0])) {
      settings = { ...settings, ...loaded };
      root = resolve(configPath, "..");
      sources = listed;
    }
  } else if (explicit) {
    throw new BuildError(`Save ${configPath} before building`);
  }
  if (typeof settings.name !== "string" || !NAME.test(settings.name)) {
    throw new BuildError("Project name must contain only letters, numbers, underscores or hyphens");
  }
  for (const field of ["c_flags", "cpp_flags", "link_flags"]) {
    const flags = settings[field];
    if (!Array.isArray(flags) || !flags.every((flag) => typeof flag === "string" && flag)) {
      throw new BuildError(`${field} must be an array of nonempty strings`);
    }
  }
  if (!sources.length || new Set(sources).size !== sources.length) throw new BuildError("List at least one source file and list each file once");
  for (const entry of sources) {
    if (!C_SOURCES.has(extname(entry)) && !CPP_SOURCES.has(extname(entry))) {
      throw new BuildError(`Expected an existing C or C++ source file: ${entry}`);
    }
    if (!existsSync(entry)) throw new BuildError(`Expected an existing C or C++ source file: ${entry}`);
  }
  return { root, settings, sources };
}

/** Command plan for one build; the editor prints these and runs them in order. */
export function buildPlan(source, { singleFile = true, env = process.env } = {}) {
  const path = resolve(String(source));
  let root;
  let settings;
  let sources;
  if (singleFile) {
    if (!C_SOURCES.has(extname(path)) && !CPP_SOURCES.has(extname(path))) {
      throw new BuildError(`Expected an existing C or C++ source file: ${path}`);
    }
    if (!existsSync(path)) throw new BuildError(`Expected an existing C or C++ source file: ${path}`);
    root = resolve(path, "..");
    sources = [path];
    settings = defaultConfig(path);
    const options = fileBuildOptions(path);
    const key = C_SOURCES.has(extname(path)) ? "c_flags" : "cpp_flags";
    settings[key] = [...settings[key], ...(options.compile_flags || [])];
    settings.link_flags = options.link_flags || [];
  } else {
    ({ root, settings, sources } = readConfig(path));
  }
  const output = join(root, ".devterm", "build");
  const filename = settings.name + (process.platform === "win32" ? ".exe" : "");
  const executable = join(output, filename);
  const steps = [];
  const objects = [];
  let usesCpp = false;
  const work = mkdtempSync(join(tmpdir(), "devterm-build-"));
  try {
    mkdirSync(output, { recursive: true });
  } catch {
    // The compiler reports a real permission problem with a clearer message.
  }
  sources.forEach((entry, index) => {
    const cpp = !C_SOURCES.has(extname(entry));
    usesCpp = usesCpp || cpp;
    const object = join(work, `${index}.o`);
    objects.push(object);
    steps.push({
      kind: "compile",
      file: entry,
      cwd: root,
      command: [...driver(cpp, env), ...settings[cpp ? "cpp_flags" : "c_flags"], "-c", entry, "-o", object],
    });
  });
  const staged = join(work, filename);
  steps.push({
    kind: "link",
    file: null,
    cwd: root,
    command: [...driver(usesCpp, env), ...objects, ...settings.link_flags, "-o", staged],
  });
  return { name: settings.name, root, sources, executable, steps, work, staged, log: [] };
}

/** Run one planned command, capturing its output into the plan log. */
export function runStep(step, plan, { env = process.env, onOutput = null } = {}) {
  const result = spawnSync(step.command[0], step.command.slice(1), {
    cwd: step.cwd,
    env,
    encoding: "utf8",
    windowsHide: true,
    stdio: ["ignore", "pipe", "pipe"],
  });
  const text = `${result.stdout || ""}${result.stderr || ""}`;
  if (text) {
    for (const line of text.split(/\r?\n/)) {
      if (!line) continue;
      plan.log.push(line);
      if (onOutput) onOutput(line);
    }
  }
  if (result.error) throw new BuildError(`${step.command[0]}: ${result.error.message}`);
  if (result.status !== 0) throw new BuildError(`Build failed (exit ${result.status})`);
  return result.status;
}

/** Compile and link; returns the executable path. Throws BuildError. */
export function build(source, options = {}) {
  const plan = buildPlan(source, options);
  try {
    for (const step of plan.steps) runStep(step, plan, options);
    mkdirSync(resolve(plan.executable, ".."), { recursive: true });
    renameSync(plan.staged, plan.executable);
    return { executable: plan.executable, root: plan.root, name: plan.name, log: plan.log };
  } finally {
    try {
      rmSync(plan.work, { recursive: true, force: true });
    } catch {
      // A leftover temp folder is harmless.
    }
  }
}

/** Build, then run the executable with inherited stdio; returns its exit code. */
export function run(source, options = {}) {
  const built = build(source, options);
  const result = spawnSync(built.executable, [], { cwd: built.root, stdio: "inherit", windowsHide: false });
  return { ...built, code: result.status ?? 0 };
}

/** Leave the full-screen UI: bracketed paste, focus events and the alt screen out. */
export function suspendUi(stream = process.stdout) {
  try {
    stream.write("\x1b[?2004l\x1b[?1002l\x1b[?1006l\x1b[?25h\x1b[?1049l");
  } catch {
    // Writing to a closed stdout is not an error worth reporting.
  }
}

/** Take the terminal back and repaint from a clean screen. */
export function resumeUi(stream = process.stdout) {
  try {
    stream.write("\x1b[?1049h\x1b[H\x1b[2J");
  } catch {
    // See suspendUi.
  }
}

/** Clear the visible screen and park the cursor where child output starts. */
export function clearForChild(stream = process.stdout) {
  try {
    cursorTo(stream, 0, 0);
    clearScreenDown(stream);
  } catch {
    // See suspendUi.
  }
}
