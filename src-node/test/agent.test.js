import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { AgentSession, MISSING_BINARY, buildArgv, launchAgentTui, resolveCodex } from "../agent.js";

test("buildArgv produces the plain-UI invocation", () => {
  const argv = buildArgv({ binary: "/opt/codex-cpp", root: "/work/project", prompt: "why does it fail", journal: null });
  assert.deepEqual(argv, ["--ui", "plain", "--root", "/work/project", "why does it fail"]);
});

test("buildArgv keeps the agent journal out of the project", () => {
  const argv = buildArgv({ binary: "/opt/codex-cpp", root: "/work", prompt: "hi", journal: "/home/u/.config/devterm/agent" });
  assert.deepEqual(argv, ["--ui", "plain", "--root", "/work",
    "--session-dir", "/home/u/.config/devterm/agent", "hi"]);
  assert.ok(argv.indexOf("--session-dir") < argv.length - 1);
});

test("buildArgv handles a missing prompt and root", () => {
  assert.deepEqual(buildArgv({ journal: null }), ["--ui", "plain", "--root", "", ""]);
});

test("launchAgentTui describes the full-screen invocation", () => {
  const data = launchAgentTui({ binary: "/opt/codex-cpp", root: "/work", journal: null });
  assert.equal(data.binary, "/opt/codex-cpp");
  assert.deepEqual(data.argv, ["--ui", "tui", "--root", "/work"]);
  assert.equal(launchAgentTui({ root: "/work" }), null);
});

test("resolveCodex finds the bundled agents folder beside the executable", () => {
  const root = mkdtempSync(join(tmpdir(), "devterm-agent-bundle-"));
  try {
    mkdirSync(join(root, "agents"));
    const bundled = join(root, "agents", "codex-cpp");
    writeFileSync(bundled, "");
    assert.equal(resolveCodex({ env: {}, execPath: join(root, "node") }), bundled);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("resolveCodex prefers DEVTERM_CODEX, then the executable folder, then PATH", () => {
  const root = mkdtempSync(join(tmpdir(), "devterm-agent-"));
  try {
    const beside = join(root, "codex-cpp");
    writeFileSync(beside, "");
    const override = join(root, "custom-codex");
    writeFileSync(override, "");
    assert.equal(resolveCodex({ env: { DEVTERM_CODEX: override }, execPath: join(root, "node") }), override);
    assert.equal(resolveCodex({ env: {}, execPath: join(root, "node") }), beside);
    assert.equal(resolveCodex({ env: { DEVTERM_CODEX: join(root, "missing") }, execPath: join(tmpdir(), "elsewhere", "node") }), null);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("PATH lookup finds codex-cpp", () => {
  const root = mkdtempSync(join(tmpdir(), "devterm-agent-path-"));
  try {
    const binary = join(root, "codex-cpp");
    writeFileSync(binary, "");
    const found = resolveCodex({ env: { PATH: root }, execPath: join(root, "node") });
    assert.equal(found, binary);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("a session without a binary reports the exact missing text", async () => {
  const session = new AgentSession({ binary: null, root: process.cwd() });
  const code = await session.start("hello");
  assert.equal(code, null);
  assert.equal(session.transcript.length, 2);
  assert.equal(session.transcript[0].kind, "prompt");
  assert.equal(session.transcript[1].text, MISSING_BINARY);
  assert.equal(MISSING_BINARY, "codex-cpp was not found. Set DEVTERM_CODEX or install it, then run chat again.");
});

test("transcript keeps the prompt before the output", () => {
  const session = new AgentSession({ binary: null });
  session.push("prompt", "explain main");
  session.push("tool", "reading main.cpp");
  assert.deepEqual(session.transcript.map((entry) => entry.kind), ["prompt", "tool"]);
  session.close();
  assert.equal(session.transcript.length, 0);
});

test("cancel and close are safe without a running child", () => {
  const session = new AgentSession({ binary: null });
  assert.equal(session.cancel(), false);
  assert.equal(session.busy, false);
  session.close();
  assert.equal(session.closed, true);
});
