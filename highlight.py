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

TOKEN = re.compile(
    r'(?P<raw>(?:u8|u|U|L)?R"(?P<delimiter>[^\s()\\]{0,16})\()'
    r'|(?P<comment>//.*|/\*)'
    r"""|(?P<string>(?:u8|u|U|L)?(?:"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?))"""
    r"|(?P<number>\b(?:0[xX][\da-fA-F']+|0[bB][01']+|[\d][\d']*(?:\.[\d']*)?(?:[eE][+-]?[\d']+)?)[a-zA-Z0-9_]*)"
    r"|(?P<word>\b[A-Za-z_]\w*)"
    r"|(?P<directive>^\s*#\s*[A-Za-z_]\w*)"
)


def lex(line, state):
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
            if match[0] in KEYWORDS:
                spans.append((start, offset, "keyword"))
        else:
            spans.append((start, offset, kind))
    return spans, state
