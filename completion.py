"""Prefix completion for C and C++ source buffers."""
import re

from highlight import KEYWORDS, lex

PREFIX = re.compile(r"\b[A-Za-z_]\w*$")
DIRECTIVE = re.compile(r"^\s*#\s*([a-z_]*)$")
INCLUDE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]*)$')
DECLARATION = re.compile(
    r'(?:^|[;{(,])\s*(?:(?:\b(?:const|volatile|static|extern|inline|constexpr)\b)\s+)*'
    r'(?:[A-Za-z_]\w*(?:::\w+)*(?:<[^;{}()]*>)?[ \t*&]+)+?'
    r'([A-Za-z_]\w*)\s*(?=[(=;,)[{}])'
)
NON_TYPES = {"return", "throw", "else", "case", "goto", "new", "delete"}
HEADERS = (
    "algorithm", "array", "chrono", "cmath", "cstddef", "cstdint", "cstdio",
    "cstdlib", "cstring", "fstream", "functional", "iostream", "iterator",
    "limits", "map", "memory", "numeric", "optional", "queue", "set", "span",
    "sstream", "stack", "string", "string_view", "tuple", "unordered_map",
    "unordered_set", "utility", "vector", "assert.h", "ctype.h", "math.h",
    "stddef.h", "stdint.h", "stdio.h", "stdlib.h", "string.h",
)
DIRECTIVES = {
    "include": (('include <header>', 'include <', '>'),
                ('include "header"', 'include "', '"')),
    "define": (("define", "define ", ""),),
    "ifdef": (("ifdef", "ifdef ", ""),),
    "ifndef": (("ifndef", "ifndef ", ""),),
    "endif": (("endif", "endif", ""),),
    "pragma": (("pragma", "pragma ", ""),),
}


def symbols(lines):
    state = None
    result = {}
    for line in lines:
        spans, state = lex(line, state)
        code = list(line)
        for start, end, kind in spans:
            if kind in {"comment", "string", "directive"}:
                code[start:end] = " " * (end - start)
        code = "".join(code)
        for match in DECLARATION.finditer(code):
            name = match[1]
            declaration = code[match.start():match.start(1)]
            if name not in KEYWORDS and not NON_TYPES.intersection(declaration.split()):
                result[name] = "fn" if code[match.end():].startswith("(") else "var"
    return result


def candidates(before, after, path, lines, in_code):
    directive = DIRECTIVE.fullmatch(before)
    if directive:
        prefix = directive[1]
        return len(prefix), [(label, "pp", text, closing) for name, entries in DIRECTIVES.items()
                             if name.startswith(prefix) for label, text, closing in entries]
    include = INCLUDE.fullmatch(before)
    if include:
        delimiter, prefix = include.groups()
        if delimiter == "<":
            headers, closing = HEADERS, ">"
        else:
            parent, separator, _ = prefix.rpartition("/")
            try:
                headers = sorted((parent + separator) + entry.name
                                 for entry in (path.parent / parent).iterdir()
                                 if entry.suffix in {".h", ".hpp", ".hh", ".hxx"})
            except OSError:
                headers = []
            closing = '"'
        return len(prefix), [(name, "hdr", name, "" if after.startswith(closing) else closing)
                             for name in headers if name.startswith(prefix)]
    prefix = PREFIX.search(before)
    if not in_code or not prefix or (after and (after[0].isalnum() or after[0] == "_")):
        return 0, []
    word = prefix[0]
    names = dict.fromkeys(KEYWORDS, "kw")
    names.update(symbols(lines))
    return len(word), [(name, names[name], name, "") for name in sorted(names)
                       if name.startswith(word) and name != word]
