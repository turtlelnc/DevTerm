"""The reading mode model: file tree entries, preview modes and preview rows."""
from pathlib import Path

from markdown_render import render_markdown

MODES = ("markdown", "code", "text", "binary", "image", "empty")
MARKDOWN = {".md", ".markdown", ".mdx", ".mdown"}
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico"}
CODE = {
    ".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".hh", ".hxx", ".inl", ".ipp",
    ".py", ".js", ".mjs", ".cjs", ".ts", ".tsx", ".json", ".yml", ".yaml",
    ".toml", ".sh", ".bash", ".zsh", ".rs", ".go", ".css", ".html", ".lua",
    ".cmake", ".mk", ".ini", ".xml", ".sql", ".java", ".cs", ".swift", ".kt",
}
SKIP = {".git", "node_modules"}
EMPTY_MESSAGE = "Empty file."
BINARY_MESSAGE = "Binary file, no preview."
IMAGE_MESSAGE = "Image preview is not available in the terminal."
MAX_BYTES = 1_048_576
BLOCK = 8192


class Entry:
    """One row of the reading file tree."""

    __slots__ = ("name", "path", "depth", "is_dir", "expanded")

    def __init__(self, name, path, depth, is_dir, expanded=False):
        self.name = name
        self.path = path
        self.depth = depth
        self.is_dir = is_dir
        self.expanded = expanded

    def __repr__(self):
        kind = "dir" if self.is_dir else "file"
        return f"Entry({self.name!r}, {kind}, depth={self.depth})"


def preview_mode(path):
    """Classify one file the way reading mode needs it."""
    path = Path(path)
    suffix = path.suffix.casefold()
    try:
        if not path.is_file() or path.stat().st_size == 0:
            return "empty"
    except OSError:
        return "empty"
    if suffix in IMAGES:
        return "image"
    if suffix in MARKDOWN:
        return "markdown"
    try:
        with path.open("rb") as stream:
            head = stream.read(BLOCK)
    except OSError:
        return "empty"
    if b"\0" in head:
        return "binary"
    try:
        head.decode("utf-8")
    except UnicodeDecodeError:
        if not head[-1] & 0x80:
            return "binary"
        return "binary"
    return "code" if suffix in CODE else "text"


def read_preview(path, max_bytes=MAX_BYTES):
    """Return (text, truncated, mode) for one file, never raising for bad input."""
    path = Path(path)
    mode = preview_mode(path)
    if mode in ("binary", "image", "empty"):
        return "", False, mode
    try:
        with path.open("rb") as stream:
            data = stream.read(max_bytes + 1)
    except OSError:
        return "", False, mode
    truncated = len(data) > max_bytes
    text = data[:max_bytes].decode("utf-8", "replace")
    if text.startswith("\ufeff"):
        text = text[1:]
    return text.replace("\r\n", "\n").replace("\r", "\n"), truncated, mode


def list_entries(root, expanded):
    """Flatten the tree under root, honouring the set of expanded folders."""
    root = Path(root)
    if not root.is_dir():
        return []
    entries = []
    walk(root, 0, set(expanded or ()), entries, set())
    return entries


def walk(folder, depth, expanded, entries, seen):
    try:
        resolved = folder.resolve()
    except OSError:
        return
    if resolved in seen:
        return
    seen.add(resolved)
    try:
        children = list(folder.iterdir())
    except OSError:
        return
    children = [child for child in children if child.name not in SKIP]
    children.sort(key=lambda child: (not child.is_dir(), child.name.casefold()))
    for child in children:
        is_dir = child.is_dir()
        opened = is_dir and child in expanded
        entries.append(Entry(child.name, child, depth, is_dir, opened))
        if opened:
            walk(child, depth + 1, expanded, entries, seen)


def clip(text, limit):
    """Clip one row to a number of cells, counting East Asian characters twice."""
    if limit <= 0:
        return ""
    if text.isascii():
        return text[:limit]
    width = 0
    for index, character in enumerate(text):
        step = 2 if ord(character) > 0x2E7F else 1
        if width + step > limit:
            return text[:index]
        width += step
    return text


def wrap_lines(rows, width, *, numbered=False, first=1):
    """Clip rows to width, optionally prefixing right-aligned line numbers."""
    width = max(8, int(width))
    gutter = len(str(first + max(0, len(rows) - 1))) + 2 if numbered else 0
    body = max(1, width - gutter)
    output = []
    for offset, row in enumerate(rows):
        text = row if isinstance(row, str) else "".join(span[0] for span in row)
        visible = clip(text, body)
        output.append(f"{first + offset:>{gutter - 2}}  {visible}" if numbered else visible)
    return output


def preview_rows(path, width, max_bytes=MAX_BYTES):
    """Return (rows, mode, truncated) ready to paint for one file."""
    if path is None:
        return ["Open a file with Enter or Ctrl+O."], "empty", False
    text, truncated, mode = read_preview(path, max_bytes)
    if mode == "markdown":
        return render_markdown(text, max(20, width)), mode, truncated
    if mode in ("code", "text"):
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        return wrap_lines(lines, width, numbered=True), mode, truncated
    if mode == "binary":
        return [BINARY_MESSAGE], mode, truncated
    if mode == "image":
        return [IMAGE_MESSAGE], mode, truncated
    return [EMPTY_MESSAGE], mode, truncated
