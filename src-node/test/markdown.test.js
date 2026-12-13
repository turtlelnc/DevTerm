import test from "node:test";
import assert from "node:assert/strict";
import { inline, renderMarkdown, wrap } from "../markdown.js";

const plain = (line) => line.map((span) => span.text).join("");
const stylesOf = (lines) => new Set(lines.flat().map((span) => span.style));

test("headings render with level styles", () => {
  const lines = renderMarkdown("# One\n\n## Two\n\n### Three", 80);
  assert.equal(plain(lines[0]), "One");
  assert.ok(stylesOf(lines).has("h1"));
  assert.ok(stylesOf(lines).has("h2"));
  assert.ok(stylesOf(lines).has("h3"));
});

test("paragraphs wrap at the given width", () => {
  const text = "word ".repeat(40).trim();
  const lines = renderMarkdown(text, 20);
  assert.ok(lines.length > 1);
  for (const line of lines) assert.ok(plain(line).length <= 20);
});

test("fenced code keeps its lines and marks the language", () => {
  const lines = renderMarkdown("```c\nint x = 1;\n```", 80);
  assert.ok(lines.some((line) => line[0].style === "fenceLang" && line[0].text === "c"));
  assert.ok(lines.some((line) => line[0].style === "code" && plain(line).includes("int x = 1;")));
  assert.equal(lines.filter((line) => line[0].style === "fence").length, 2);
});

test("indented code blocks render too", () => {
  const lines = renderMarkdown("    indented code", 80);
  assert.ok(lines.some((line) => line[0].style === "code"));
});

test("bullet lists keep a hanging indent", () => {
  const lines = renderMarkdown("- one\n- two", 80);
  assert.equal(lines[0][0].style, "bullet");
  assert.equal(plain(lines[0]).trim(), "\u2022 one");
  assert.equal(lines.length, 2);
});

test("ordered lists number items", () => {
  const lines = renderMarkdown("1. first\n2. second", 80);
  assert.equal(plain(lines[0]).trim(), "1. first");
  assert.equal(plain(lines[1]).trim(), "2. second");
});

test("blockquotes are dim and indented", () => {
  const lines = renderMarkdown("> quoted words", 80);
  assert.ok(lines[0].every((span) => span.style.includes("quote")));
  assert.equal(plain(lines[0]).trim(), "quoted words");
});

test("thematic breaks draw a dim rule", () => {
  const lines = renderMarkdown("---", 80);
  assert.equal(lines[0][0].style, "rule");
});

test("GFM tables render the header, rule and rows", () => {
  const lines = renderMarkdown("| Name | Value |\n| --- | ---: |\n| a | 1 |", 80);
  assert.match(plain(lines[0]), /Name/);
  assert.ok(lines[1].some((span) => span.style === "dim"));
  assert.match(plain(lines[2]), /a/);
});

test("inline markup carries bold, italic, code and link styles", () => {
  const { spans } = inline("a **b** *c* `d` [e](https://f.dev)");
  const styles = new Set(spans.map((span) => span.style));
  assert.ok(styles.has("bold"));
  assert.ok(styles.has("italic"));
  assert.ok(styles.has("code"));
  assert.ok(styles.has("link"));
  assert.ok(spans.some((span) => span.text.includes("https://f.dev")));
});

test("reference links resolve from definitions", () => {
  const lines = renderMarkdown("[label][ref]\n\n[ref]: https://example.com", 80);
  assert.ok(lines.some((line) => plain(line).includes("https://example.com")));
});

test("renderMarkdown never throws", () => {
  assert.deepEqual(renderMarkdown(null, 80), []);
  assert.ok(Array.isArray(renderMarkdown("```\nunclosed", 20)));
  assert.ok(Array.isArray(renderMarkdown("| a | b |\n| - |", 10)));
  assert.ok(Array.isArray(renderMarkdown("", 80)));
});

test("wrap keeps styled spans and honours the hanging indent", () => {
  const lines = wrap([{ text: "alpha beta gamma", style: "bold" }], 10, "", "  ");
  assert.equal(lines.length > 1, true);
  assert.equal(lines[1][0].text, "  ");
});