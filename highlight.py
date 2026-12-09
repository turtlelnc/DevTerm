"""Lightweight C and C++ lexical highlighting."""
import re

KEYWORDS = set("""
alignas alignof asm auto bool break case catch char char8_t char16_t char32_t class
concept const consteval constexpr constinit continue co_await co_return co_yield
decltype default delete do double else enum explicit export extern false float for
friend goto if inline int long mutable namespace new noexcept nullptr operator
private protected public register requires restrict return short signed sizeof static
static_assert struct switch template this thread_local throw true try typedef typeid
typename union unsigned using virtual void volatile wchar_t while _Atomic _Bool
_Generic _Static_assert _Thread_local
""".split())

BUILTIN_TYPES = set("""
auto bool char char8_t char16_t char32_t double float int long short signed unsigned
void wchar_t _Bool _Complex _Imaginary
""".split())
KEYWORDS.update(BUILTIN_TYPES)
LITERALS = {"true", "false", "nullptr"}
SYMBOL_STYLES = {"type": "type", "fn": "function", "macro": "macro", "namespace": "namespace"}
FOLLOWING = re.compile(r"\s*(::|\()")
HEADER = re.compile(r'\s*(<[^>]+>|"[^"]*")')


def identifier_style(word, line, offset, names):
    if word in BUILTIN_TYPES:
        return "type"
    if word in LITERALS:
        return "number"
    if word in KEYWORDS:
        return "keyword"
    if names is None:
        return None
    kind = names.get(word)
    if kind in SYMBOL_STYLES:
        return SYMBOL_STYLES[kind]
    following = FOLLOWING.match(line, offset)
    if following and following[1] == "::":
        return "namespace"
    if following and kind is None:
        return "function"
    return None


TOKEN = re.compile(
    r'(?P<raw>(?:u8|u|U|L)?R"(?P<delimiter>[^\s()\\]{0,16})\()'
    r'|(?P<comment>//.*|/\*)'
    r"""|(?P<string>(?:u8|u|U|L)?(?:"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?))"""
    r"|(?P<number>\b(?:0[xX][\da-fA-F']+|0[bB][01']+|[\d][\d']*(?:\.[\d']*)?(?:[eE][+-]?[\d']+)?)[a-zA-Z0-9_]*)"
    r"|(?P<word>\b[A-Za-z_]\w*)"
    r"|(?P<directive>^\s*#\s*[A-Za-z_]\w*)"
)


def lex(line, state, names=None):
    spans = []
    offset = 0
    while offset < len(line):
        if state:
            closing, style = state
            end = line.find(closing, offset)
            if end < 0:
                spans.append((offset, len(line), style))
                return spans, state
            end += len(closing)
            spans.append((offset, end, style))
            offset, state = end, None
            continue
        match = TOKEN.search(line, offset)
        if not match:
            break
        start, offset = match.span()
        kind = match.lastgroup
        if kind == "raw":
            state = (")" + match["delimiter"] + '"', "string")
            spans.append((start, offset, "string"))
        elif kind == "comment" and match[0] == "/*":
            state = ("*/", "comment")
            spans.append((start, offset, "comment"))
        elif kind == "word":
            style = identifier_style(match[0], line, offset, names)
            if style:
                spans.append((start, offset, style))
        elif kind == "directive" and match[0].split("#", 1)[1].strip() in {"include", "include_next"}:
            spans.append((start, offset, kind))
            if header := HEADER.match(line, offset):
                spans.append((*header.span(1), "string"))
                offset = header.end()
        else:
            spans.append((start, offset, kind))
    return spans, state
