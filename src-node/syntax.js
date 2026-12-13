// C/C++ lexical tinting shared by the editor and reading mode. Returns spans of
// {start, end, style} over one line; the style set is small and stable.

export const KEYWORDS = new Set(
  ["alignas", "alignof", "asm", "auto", "bool", "break", "case", "catch", "char", "char8_t", "char16_t", "char32_t",
    "class", "concept", "const", "consteval", "constexpr", "constinit", "continue", "co_await", "co_return", "co_yield",
    "decltype", "default", "delete", "do", "double", "else", "enum", "explicit", "export", "extern", "false", "float",
    "for", "friend", "goto", "if", "inline", "int", "long", "mutable", "namespace", "new", "noexcept", "nullptr",
    "operator", "private", "protected", "public", "register", "requires", "restrict", "return", "short", "signed",
    "sizeof", "static", "static_assert", "struct", "switch", "template", "this", "thread_local", "throw", "true",
    "try", "typedef", "typeid", "typename", "union", "unsigned", "using", "virtual", "void", "volatile", "wchar_t",
    "while", "_Atomic", "_Bool", "_Generic", "_Static_assert", "_Thread_local"].map((word) => word.toLowerCase()),
);

export const TYPES = new Set(
  ["auto", "bool", "char", "char8_t", "char16_t", "char32_t", "double", "float", "int", "long", "short", "signed",
    "unsigned", "void", "wchar_t", "_bool", "_complex", "_imaginary"].map((word) => word.toLowerCase()),
);

export const LITERALS = new Set(["true", "false", "nullptr", "null"]);

const TOKEN = /\/\*.*?\*\/|\/\/.*$|"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?|\b(?:0[xX][\da-fA-F']+|0[bB][01']+|[\d][\d']*(?:\.[\d']*)?(?:[eE][+-]?[\d']+)?)[a-zA-Z0-9_]*|\b[A-Za-z_]\w*|^\s*#\s*[A-Za-z_]\w*|<[^<>\s]+>/g;

/** Split one line into weighted spans; unmarked text is "plain". */
export function lexLine(line, { functions = null } = {}) {
  const source = String(line ?? "");
  const spans = [];
  let last = 0;
  let match = TOKEN.exec(source);
  while (match !== null) {
    const token = match[0];
    const start = match.index;
    const style = styleFor(token, source, start + token.length, functions);
    if (style) {
      if (start > last) spans.push({ start: last, end: start, style: "plain" });
      spans.push({ start, end: start + token.length, style });
      last = start + token.length;
    }
    match = TOKEN.exec(source);
  }
  if (last < source.length) spans.push({ start: last, end: source.length, style: "plain" });
  return spans;
}

function styleFor(token, line, end, functions) {
  if (token.startsWith("//") || token.startsWith("/*")) return "comment";
  if (token.startsWith("\"") || token.startsWith("'")) return "string";
  if (/^\s*#/.test(token)) return "directive";
  if (/^<[^>]+>$/.test(token) && /^\s*#\s*include/.test(line)) return "string";
  if (/^[\d.]/.test(token)) return "number";
  const word = token.toLowerCase();
  if (LITERALS.has(word)) return "number";
  if (TYPES.has(word)) return "type";
  if (KEYWORDS.has(word)) return "keyword";
  if (/^[A-Za-z_]/.test(token) && functions && functions.has(token)) return "function";
  return null;
}
