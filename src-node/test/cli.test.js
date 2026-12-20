import test from "node:test";
import assert from "node:assert/strict";
import { helpText, main, parseArgs, versionText, USAGE } from "../cli.js";

function sink() {
  return { text: "", write(chunk) { this.text += chunk; } };
}

test("the version line matches the release", () => {
  assert.equal(versionText(), "DevTerm v0.12.1(build 261220)");
});

test("--version prints one line and exits 0", async () => {
  const out = sink();
  const code = await main(["--version"], { out, err: sink(), env: {} });
  assert.equal(code, 0);
  assert.equal(out.text.trim(), "DevTerm v0.12.1(build 261220)");
});

test("--help lists every flag", async () => {
  const out = sink();
  const code = await main(["--help"], { out, err: sink(), env: {} });
  assert.equal(code, 0);
  const body = helpText();
  for (const flag of ["--build", "--run", "--reading", "--selftest", "--no-mouse", "--no-colour", "--help", "--version"]) {
    assert.ok(body.includes(flag), flag);
  }
});

test("an unknown flag exits 2 with a one-line usage message", async () => {
  const err = sink();
  const code = await main(["--wat"], { out: sink(), err, env: {} });
  assert.equal(code, 2);
  assert.match(err.text, /unknown option --wat/);
  assert.ok(err.text.includes(USAGE));
});

test("flags parse into options", () => {
  assert.deepEqual(parseArgs(["main.cpp"]), {
    file: "main.cpp", action: null, reading: null, command: null, selftest: false, help: false,
    version: false, mouse: true, colour: true,
  });
  assert.equal(parseArgs(["--build", "project.json"]).action, "build");
  assert.equal(parseArgs(["--run", "main.cpp"]).action, "run");
  assert.equal(parseArgs(["--no-mouse", "--no-colour", "x.cpp"]).mouse, false);
  assert.equal(parseArgs(["--no-mouse", "--no-colour", "x.cpp"]).colour, false);
  assert.equal(parseArgs(["--reading", "."]).reading, ".");
  assert.equal(parseArgs(["--build"]).file, "main.cpp");
});

test("bare command words open their screen", () => {
  assert.equal(parseArgs(["reading", "notes.md"]).reading, "notes.md");
  assert.equal(parseArgs(["reading"]).reading, ".");
  const chat = parseArgs(["chat", "main.cpp"]);
  assert.equal(chat.command, "chat");
  assert.equal(chat.file, "main.cpp");
  assert.equal(parseArgs(["agent"]).command, "agent");
  assert.equal(parseArgs(["palette"]).command, "palette");
  assert.equal(parseArgs(["main.cpp"]).command, null);
});

test("--build without a file falls back to main.cpp", () => {
  assert.equal(parseArgs(["--build", "--run"]).file, "main.cpp");
});

test("--selftest runs without a terminal", async () => {
  const out = sink();
  const code = await main(["--selftest"], { out, err: sink(), env: {} });
  assert.equal(code, 0);
  assert.match(out.text, /SELFTEST OK/);
});