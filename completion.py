"""Prefix completion for C and C++ source buffers."""
from bisect import bisect_left
from collections import ChainMap
from functools import lru_cache
from pathlib import Path
import re
import subprocess

from devterm_build import BuildError, C_SOURCES, bundled_compiler, driver, file_build_options

from highlight import KEYWORDS, lex
from syntax_tree import tree_declarations

PREFIX = re.compile(r"\b[A-Za-z_]\w*$")
DIRECTIVE = re.compile(r"^\s*#\s*([a-z_]*)$")
INCLUDE = re.compile(r'^\s*#\s*include\s*([<"])([^>"]*)$')
DECLARATION = re.compile(
    r'(?:^|[;{(,])\s*(?:(?:\b(?:const|volatile|static|extern|inline|constexpr)\b)\s+)*'
    r'(?:[A-Za-z_]\w*(?:::\w+)*(?:<[^;{}()]*>)?[ \t*&]+)+?'
    r'([A-Za-z_]\w*)\s*(?=[(=;,)\[{}])'
)
NEXT_DECLARATOR = re.compile(
    r"[ \t*&]*([A-Za-z_]\w*)[ \t]*(?=$|[=;,()\[{}])"
)
DECLARATOR_DELIMITERS = re.compile(r"[(){}\[\],;]")
NON_TYPES = {"return", "throw", "else", "case", "goto", "new", "delete"}
IMPORT = re.compile(r'^\s*#\s*include\s*(?:<([^>]+)>|"([^"]+)")')
TYPE = re.compile(
    r"\b(?:class|struct|enum(?:\s+class)?|union)\s+(?:_+[A-Z][A-Z0-9_]*\s+)*([A-Za-z_]\w*)"
)
ALIAS = re.compile(r"\busing\s+([A-Za-z_]\w*)\s*=")
TYPEDEF = re.compile(r"\btypedef\s+[^;{}]+?\b([A-Za-z_]\w*)\s*;")
NAMESPACE = re.compile(r"\bnamespace\s+([A-Za-z_]\w*)\s*(?=[{=])")
MACRO = re.compile(r"^\s*#\s*define\s+([A-Za-z_]\w*)")
DIRECTIVES = {
    "include": (('include <header>', 'include <', '>'),
                ('include "header"', 'include "', '"')),
    "define": (("define", "define ", ""),),
    "ifdef": (("ifdef", "ifdef ", ""),),
    "ifndef": (("ifndef", "ifndef ", ""),),
    "endif": (("endif", "endif", ""),),
    "pragma": (("pragma", "pragma ", ""),),
}


@lru_cache(maxsize=16)
def symbols(lines, cpp=True):
    return {name: kind for name, (kind, _) in declarations(lines, cpp).items()}


def next_declarators(code, offset):
    """Find comma-separated names outside initializer parentheses, brackets and braces."""
    depth = 0
    for token in DECLARATOR_DELIMITERS.finditer(code, offset):
        delimiter = token[0]
        if delimiter in "([{":
            depth += 1
        elif delimiter in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0:
            if delimiter == ";":
                break
            match = NEXT_DECLARATOR.match(code, token.end())
            if not match or match[1] in KEYWORDS:
                break
            yield match[1]


@lru_cache(maxsize=16)
def declarations(lines, cpp=True):
    structural, recover = tree_declarations(lines, cpp)
    if not recover:
        return structural
    result = lexical_declarations(lines)
    for name, item in structural.items():
        if result.get(name, ("", 0))[0] != "type" or item[0] == "type":
            result[name] = item
    return result


def lexical_declarations(lines):
    state = None
    result = {}
    for row, line in enumerate(lines):
        if state is None and (macro := MACRO.match(line)):
            result[macro[1]] = ("macro", row)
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
                kind = "fn" if code[match.end():].startswith("(") else "var"
                if result.get(name, ("", 0))[0] not in {"type", "namespace", "macro"}:
                    result[name] = (kind, row)
                if kind == "var":
                    for extra in next_declarators(code, match.end()):
                        if result.get(extra, ("", 0))[0] not in {"type", "namespace", "macro"}:
                            result[extra] = ("var", row)
        for pattern, kind in ((TYPE, "type"), (ALIAS, "type"), (TYPEDEF, "type"), (NAMESPACE, "namespace")):
            for match in pattern.finditer(code):
                result[match[1]] = (kind, row)
    return result


@lru_cache(maxsize=24)
def compiler_includes(root, flags, cpp):
    try:
        command = driver(bundled_compiler(quiet=True), cpp)
        result = subprocess.run(
            [*command, *flags, "-E", "-v", "-x", "c++" if cpp else "c", "-"],
            cwd=root, input="", capture_output=True, text=True, errors="replace", timeout=8,
        )
    except (BuildError, OSError, subprocess.TimeoutExpired):
        return ()
    _, _, search = result.stderr.partition("search starts here:")
    return tuple(
        Path(line.strip()) for line in search.split("End of search list.")[0].splitlines()
        if line.startswith(" ") and Path(line.strip()).is_dir()
    )


def include_roots(path):
    cpp = path.suffix not in C_SOURCES
    try:
        options = file_build_options(path)
    except (BuildError, OSError):
        options = {}
    args = iter(options.get("compile_flags", []))
    flags = []
    options = ("-I", "-isystem", "-iquote", "-idirafter", "--sysroot")
    for arg in args:
        if arg in options:
            value = next(args, "")
            if value:
                flags.extend((arg, value))
        elif arg.startswith(options):
            flags.append(arg)
    return compiler_includes(path.parent, tuple(flags), cpp)


def imports(lines):
    state = None
    for line in lines:
        if state is None and (match := IMPORT.match(line)):
            yield (match[1] or match[2], match[2] is not None)
        _, state = lex(line, state)


@lru_cache(maxsize=2048)
def scan_header(path, modified, size, cpp):
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return {}, ()
    return symbols(tuple(lines), cpp), tuple(imports(lines))


@lru_cache(maxsize=32)
def imported_symbols(references, folder, roots, cpp=True):
    pending = [(name, quoted, folder) for name, quoted in reversed(references)]
    visited = set()
    result = {}
    while pending and len(visited) < 512:
        name, quoted, parent = pending.pop()
        directories = (parent, *roots) if quoted else roots
        for directory in directories:
            try:
                path = (directory / name).resolve()
                info = path.stat()
                if not path.is_file():
                    continue
            except OSError:
                continue
            if path in visited:
                break
            visited.add(path)
            if info.st_size <= 1_000_000:
                names, nested = scan_header(path, info.st_mtime_ns, info.st_size, cpp)
                for symbol, kind in names.items():
                    if result.get(symbol) != "type" or kind == "type":
                        result[symbol] = kind
                pending.extend((child, is_quoted, path.parent) for child, is_quoted in reversed(nested))
            break
    return result


@lru_cache(maxsize=16)
def header_references(lines):
    return tuple(imports(lines)) if any("include" in line for line in lines) else ()


def header_symbols(path, lines):
    references = header_references(tuple(lines))
    return imported_symbols(references, path.parent, include_roots(path), path.suffix not in C_SOURCES) if references else {}


class SymbolIndex:
    def __init__(self, path=None, lines=(), *, scan_headers=True):
        self.local = declarations(lines, path.suffix not in C_SOURCES) if path else {}
        refs = header_references(lines) if scan_headers else ()
        self.roots = include_roots(path) if path and scan_headers and (refs or any(
            line.lstrip().startswith("#") and "include" in line for line in lines
        )) else ()
        self.imported = imported_symbols(refs, path.parent, self.roots, path.suffix not in C_SOURCES) if refs else {}
        local_names = {name: kind for name, (kind, _) in self.local.items()}
        self.styles = ChainMap(local_names, self.imported)
        self.names = ChainMap(self.styles, dict.fromkeys(KEYWORDS, "kw"))
        self.sorted_names = sorted(name for name in self.names if not name.startswith("__"))

    def matching(self, prefix):
        start = bisect_left(self.sorted_names, prefix)
        for pos in range(start, len(self.sorted_names)):
            name = self.sorted_names[pos]
            if not name.startswith(prefix):
                break
            if name != prefix:
                yield name


EMPTY_INDEX = SymbolIndex()


def candidates(before, after, path, lines, in_code, row, recent, index=None):
    directive = DIRECTIVE.fullmatch(before)
    if directive:
        prefix = directive[1]
        return len(prefix), [(label, "pp", text, closing) for name, entries in DIRECTIVES.items()
                             if name.startswith(prefix) for label, text, closing in entries]
    include = INCLUDE.fullmatch(before)
    if include:
        delimiter, prefix = include.groups()
        closing = ">" if delimiter == "<" else '"'
        roots = index.roots if index is not None else include_roots(path)
        if delimiter == '"':
            roots = (path.parent, *roots)
        parent, separator, _ = prefix.rpartition("/")
        headers = set()
        for root in roots:
            try:
                for entry in (root / parent).iterdir():
                    name = parent + separator + entry.name
                    if name.startswith(prefix) and not entry.name.startswith((".", "__")):
                        headers.add(name + "/" if entry.is_dir() else name)
            except OSError:
                continue
        return len(prefix), [(name, "dir" if name.endswith("/") else "hdr", name,
                              "" if name.endswith("/") or after.startswith(closing) else closing)
                             for name in sorted(headers, key=lambda name: (len(name), name))]
    prefix = PREFIX.search(before)
    if not in_code or not prefix or (after and (after[0].isalnum() or after[0] == "_")):
        return 0, []
    word = prefix[0]
    if index is None:
        index = SymbolIndex(path, tuple(lines))
    local, imported = index.local, index.imported
    qualified = before[:prefix.start()].endswith("::")

    def rank(name):
        location = local.get(name, ("", row))[1]
        if qualified:
            origin = 0 if name in imported else 1
        else:
            origin = 0 if name in local and location <= row else 1 if name in local else 2 if name in imported else 3
        return origin, -recent.get(name, 0), abs(row - location), len(name), name

    return len(word), [(name, index.names[name], name, "") for name in sorted(index.matching(word), key=rank)]
