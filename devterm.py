#!/usr/bin/env python3
"""A small full-screen terminal editor for single-file C and C++ programs."""
import argparse
from bisect import bisect_left, bisect_right
from concurrent.futures import Future
import curses
import os
from pathlib import Path
import re
import shlex
import shutil
import stat
import sys
import subprocess
import tempfile
from threading import Thread
import time
import unicodedata

from devterm_build import (
    BuildError, CPP_SOURCES, C_SOURCES, HEADERS, build, file_build_options, run,
    save_file_build_options,
)
from completion import EMPTY_INDEX, SymbolIndex, candidates, imported_symbols
from highlight import lex
from file_dialogs import desktop_dialog
from preferences import OPTIONS, load_preferences, save_preferences
from agent_panel import MISSING, AgentSession, resolve_codex, text_width, transcript_rows
from clipboard import osc52, read_clipboard, write_clipboard
import commands as palette_commands
import scrollbar
from reading_model import list_entries, preview_rows

PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
HEADER_START = re.compile(r"^\s*#\s*include(?:_next)?\s*")
HEADER_BODY = re.compile(HEADER_START.pattern + r"<[^<>]*")
CLOSERS = set(PAIRS.values())
BRACKETS = re.compile(r"[(){}\[\]]")
BRACKET_CLOSE = {")": "(", "]": "[", "}": "{"}
BRACKET_COLORS = ("bracket-yellow", "bracket-magenta", "bracket-cyan", "bracket-green")
WHEEL = ("up", "down", "left", "right")
TYPE_DEFINITION = re.compile(
    r"\s*(?:class|struct|union|enum(?:\s+(?:class|struct))?)\s+[A-Za-z_]\w*"
    r"(?:\s+final)?(?:\s*:(?!:)[^;{}()]+)?\s*"
)
SELECT_MOTION = {
    curses.KEY_SLEFT: curses.KEY_LEFT, curses.KEY_SRIGHT: curses.KEY_RIGHT,
    curses.KEY_SHOME: curses.KEY_HOME, curses.KEY_SEND: curses.KEY_END,
}
CSI_KEYS = {
    "A": curses.KEY_UP, "B": curses.KEY_DOWN,
    "C": curses.KEY_RIGHT, "D": curses.KEY_LEFT,
    "H": curses.KEY_HOME, "F": curses.KEY_END,
    "1;9D": curses.KEY_HOME, "1;9C": curses.KEY_END,
    "1;2D": curses.KEY_SLEFT, "1;2C": curses.KEY_SRIGHT,
    "1;2H": curses.KEY_SHOME, "1;2F": curses.KEY_SEND,
    "1;10D": curses.KEY_SHOME, "1;10C": curses.KEY_SEND,
}
COMMAND_KEYS = {
    "a": "\x01", "b": "\x02", "r": "\x12", "s": "\x13", "o": "\x0f", "c": "\x03", "f": "\x06", "n": curses.KEY_F4, ",": curses.KEY_F6,
}
BUFFER_FIELDS = ("path", "lines", "newline", "encoding", "row", "col", "top", "left", "anchor", "syntax", "dirty", "symbol_index", "index_stale", "index_revision", "browsing", "bracket_rows", "bracket_pairs")
NAVIGATION_CODES = {57350: "D", 57351: "C", 57356: "H", 57357: "F"}
CODE_FILES = C_SOURCES | CPP_SOURCES | HEADERS
VERSION = "0.12.1"
BUILD = "261220"
PASTE_END = "\x1b[201~"
PALETTE_ROWS = 10
PALETTE_WIDTH = 64
SIDEBAR_MINIMUM = 30
SIDEBAR_SHARE = 0.4
READING_TREE = 28
BURST_TIMEOUT = 6
BURST_REPLAY = 8
BURST_BULK = 4096
# Ctrl+Shift+<letter> reaches DevTerm as a kitty or modifyOtherKeys sequence.
# The words below open the same screens as the palette commands and the flags.
COMMAND_WORDS = {"reading", "chat", "agent", "palette"}
COMMAND_CHORDS = {
    "p": "palette", "c": "sidebar", "a": "agent", "s": "save", "o": "open",
    "b": "build", "r": "run", "v": "clipboard", "f": "find", "n": "new",
}


def cells(character, column):
    if character == "\t":
        return " " * (4 - column % 4)
    if unicodedata.category(character).startswith("C"):
        return "�"
    return character


def width(text):
    return sum(0 if unicodedata.category(c) in {"Mn", "Me"} else
               2 if unicodedata.east_asian_width(c) in {"W", "F"} else 1
               for c in text)


def console_text(text):
    """PDCurses stores one WCHAR per cell. Reserve the second cell of wide glyphs."""
    if sys.platform != "win32" or text.isascii():
        return text
    return "".join(c + (" " if width(c) == 2 else "") for c in text)


def visual_column(text):
    if text.isascii() and text.isprintable():
        return len(text)
    column = 0
    for char in text:
        column += width(cells(char, column))
    return column


def fit(text, left, size, column=0):
    """Clip a line by terminal cells, preserving tab stops."""
    if text.isascii() and text.isprintable():
        return text[max(0, left - column):max(0, left + size - column)]
    parts = []
    for character in text:
        rendered = cells(character, column)
        end = column + width(rendered)
        if column >= left + size and end > column:
            break
        if end > left:
            visible = min(end, left + size) - max(left, column)
            parts.append(rendered if visible == end - column else " " * visible)
        column = end
    return "".join(parts)


def read_source(path):
    if not path.exists():
        return [""], "\n", "utf-8"
    data = path.read_bytes()
    encoding = "utf-8-sig" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
    source = data.decode(encoding)
    if "\0" in source:
        raise ValueError("This file contains binary data")
    newline = "\r\n" if "\r\n" in source else "\n"
    return source.replace("\r\n", "\n").split("\n"), newline, encoding


class Editor:
    def __init__(self, screen, path):
        self.screen = screen
        self.index_job = None
        self.paint_index = None
        self.visible_spans = {}
        self.mouse_down = False
        self.cursor_visible = True
        self.sticky_count = 0
        self.mouse_reporting = False
        self.windows_mouse = None
        self.preferences = load_preferences()
        self.buffers = {}
        self.untitled_count = 0
        self.search_text = ""
        self.completion_history = {}
        self.extended_keys = False
        self.waiting_for_keys = False
        self.mode = "editor"
        self.palette = None
        self.sidebar_open = False
        self.sidebar_focus = False
        self.sidebar_input = ""
        self.agent = None
        self.reading = None
        self.rail_drag = None
        self.burst_limit = 4_000_000
        self.sidebar_scroll = 0
        if path is None:
            self.new_file()
        else:
            self.open(path)
        self.styles = {}
        if curses.has_colors():
            curses.start_color()
            for number, (style, color) in enumerate({
                "keyword": curses.COLOR_CYAN, "string": curses.COLOR_GREEN,
                "comment": curses.COLOR_MAGENTA, "number": curses.COLOR_YELLOW,
                "directive": curses.COLOR_WHITE,
                "type": curses.COLOR_CYAN, "function": curses.COLOR_GREEN,
                "macro": curses.COLOR_YELLOW, "namespace": curses.COLOR_BLUE,
                **dict(zip(BRACKET_COLORS, (curses.COLOR_YELLOW, curses.COLOR_MAGENTA,
                                            curses.COLOR_CYAN, curses.COLOR_GREEN))),
            }.items(), 1):
                curses.init_pair(number, color, curses.COLOR_BLACK)
                weight = curses.A_BOLD if style in {"type", "function", "macro", "namespace"} else 0
                self.styles[style] = curses.color_pair(number) | weight
        self.ui = {}
        if curses.has_colors():
            for number, (name, color) in enumerate({
                "structure": curses.COLOR_CYAN, "success": curses.COLOR_GREEN,
                "failure": curses.COLOR_RED, "accent": curses.COLOR_YELLOW,
                "link": curses.COLOR_BLUE,
            }.items(), len(self.styles) + 1):
                curses.init_pair(number, color, curses.COLOR_BLACK)
                self.ui[name] = curses.color_pair(number)
        curses.raw()
        if hasattr(curses, "set_escdelay"):
            curses.set_escdelay(35)
        self.screen.keypad(True)

    def open(self, path):
        path = path.expanduser().resolve()
        if path in self.buffers:
            self.activate(path)
            return
        lines, newline, encoding = read_source(path)
        self.load_buffer(path, path, lines, newline, encoding)
        if path.exists():
            self.message = "Opened empty file" if lines == [""] else "Opened"

    def new_file(self):
        self.untitled_count += 1
        folder = self.path.parent if hasattr(self, "path") else Path.cwd()
        path = folder / f"Untitled-{self.untitled_count}.cpp"
        self.load_buffer(self.untitled_count, path, [""], "\n", "utf-8")

    def load_buffer(self, key, path, lines, newline, encoding):
        self.remember_buffer()
        self.buffer_key = key
        self.path, self.lines, self.newline, self.encoding = path, lines, newline, encoding
        self.row = self.col = self.top = self.left = 0
        self.browsing = False
        self.bracket_rows = []
        self.bracket_pairs = {}
        self.syntax = []
        self.symbol_index = EMPTY_INDEX
        self.index_stale = True
        self.index_revision = object()
        self.anchor = None
        self.matches = []
        self.selected = 0
        self.prefix_length = 0
        self.dirty = False
        self.message = "New file"

    def native_file_dialog(self, *, save=False):
        folder = self.path.parent if self.path.parent.is_dir() else Path.cwd()
        if sys.platform != "darwin":
            return desktop_dialog(folder, self.path.name, save)
        if save:
            action = 'choose file name with prompt "Save in DevTerm" default name (item 2 of argv)'
        else:
            action = 'choose file with prompt "Open in DevTerm"'
        script = (
            'on run argv\n'
            'try\n'
            'set startFolder to (POSIX file (item 1 of argv)) as alias\n'
            f'set selectedFile to {action} default location startFolder\n'
            'return POSIX path of selectedFile\n'
            'on error number -128\n'
            'return ""\n'
            'end try\n'
            'end run'
        )
        result = subprocess.run(
            ["/usr/bin/osascript", "-e", script, "--", str(folder), self.path.name],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", check=True,
        )
        name = result.stdout.removesuffix("\n")
        return Path(name) if name else None

    def choose_file(self):
        try:
            target = self.native_file_dialog()
        except (OSError, subprocess.CalledProcessError):
            self.open_prompt()
            return
        if target is not None:
            try:
                self.open(target)
            except (OSError, RuntimeError, ValueError) as error:
                self.message = f"Open failed: {error}"

    def choose_save_path(self):
        try:
            return self.native_file_dialog(save=True)
        except (OSError, subprocess.CalledProcessError):
            pass
        name = self.prompt("Save as: ", initial=str(self.path))
        if not name:
            return None
        target = Path(name).expanduser()
        if target.exists():
            confirm = self.prompt(f"Replace {target.name}? [y/N] ")
            if (confirm or "").casefold() != "y":
                return None
        return target

    def open_prompt(self):
        name = self.prompt("Open file (Esc to cancel): ")
        if name is None or not name.strip():
            return

        stripped = name.strip()
        forms = [name, stripped]
        if len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in "'\"":
            forms.append(stripped[1:-1])
        if os.name != "nt":
            try:
                words = shlex.split(stripped)
            except ValueError:
                words = []
            if len(words) == 1:
                forms.append(words[0])

        try:
            for form in dict.fromkeys(forms):
                path = Path(form).expanduser()
                candidates = (path,) if path.is_absolute() else (path, self.path.parent / path)
                for candidate in candidates:
                    if candidate.exists() or candidate.resolve() in self.buffers:
                        self.open(candidate)
                        return

            path = Path(forms[-1]).expanduser().absolute()
            answer = self.prompt(f"File not found. Create {path.name}? [y/N] ")
            if (answer or "").casefold() == "y":
                self.open(path)
            else:
                self.message = f"File not found: {path}"
        except (OSError, RuntimeError, ValueError) as error:
            self.message = f"Open failed: {error}"

    def remember_buffer(self):
        if hasattr(self, "path"):
            self.buffers[self.buffer_key] = {name: getattr(self, name) for name in BUFFER_FIELDS}

    def activate(self, key):
        self.remember_buffer()
        for name, value in self.buffers[key].items():
            setattr(self, name, value)
        self.buffer_key = key
        self.matches = []
        self.message = "Opened"

    def cycle_buffer(self, offset):
        self.remember_buffer()
        paths = list(self.buffers)
        self.activate(paths[(paths.index(self.buffer_key) + offset) % len(paths)])

    def quit_editor(self):
        self.remember_buffer()
        original = self.buffer_key
        for key in list(self.buffers):
            self.activate(key)
            if not self.confirm_leave():
                self.activate(original)
                return False
            if key == original:
                original = self.buffer_key
        return True

    def find(self, *, again=False):
        if not again:
            query = self.prompt("Find in this file: ")
            if not query:
                return
            self.search_text = query
        query = self.search_text
        if not query:
            return
        text = "\n".join(self.lines)
        start = sum(len(line) + 1 for line in self.lines[:self.row]) + self.col
        found = text.find(query, start)
        if found < 0:
            found = text.find(query)
        if found < 0:
            self.message = f"No matches for {query}"
            return
        self.browsing = False
        self.row = text.count("\n", 0, found)
        column = found - text.rfind("\n", 0, found) - 1
        self.anchor = (self.row, column)
        self.col = column + len(query)
        self.message = "F3 next match"

    def save(self):
        temporary = None
        try:
            untitled = isinstance(self.buffer_key, int)
            target = self.choose_save_path() if untitled else self.path
            if target is None:
                self.message = "Save canceled"
                return False
            target = target.resolve()
            if untitled and target in self.buffers:
                self.message = "Save failed: file already open in another tab"
                return False
            existing_mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else None
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(self.newline.join(self.lines).encode(self.encoding))
            if existing_mode is not None:
                temporary.chmod(existing_mode)
            os.replace(temporary, target)
        except (OSError, RuntimeError, ValueError) as error:
            self.message = f"Save failed: {error}"
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        if untitled:
            self.buffers = {
                (target if key == self.buffer_key else key): state
                for key, state in self.buffers.items()
            }
            self.buffer_key = self.path = target
        self.dirty = False
        self.remember_buffer()
        self.message = "Saved"
        if self.path.suffix in HEADERS:
            imported_symbols.cache_clear()
            for state in self.buffers.values():
                state["index_stale"] = True
                state["index_revision"] = object()
            self.mark_index_stale()
        return True

    def gutter_width(self):
        return max(4, len(str(len(self.lines))) + 2) if self.preferences["line_numbers"] else 0

    def mouse_mode(self, enabled):
        active = enabled and self.preferences["mouse"]
        self.mouse_down = False
        mask = curses.BUTTON1_PRESSED | curses.BUTTON1_RELEASED | curses.BUTTON1_CLICKED
        mask |= getattr(curses, "BUTTON1_DOUBLE_CLICKED", 0)
        mask |= getattr(curses, "BUTTON1_TRIPLE_CLICKED", 0)
        mask |= getattr(curses, "REPORT_MOUSE_POSITION", 0)
        for number in range(4, 8):
            mask |= getattr(curses, f"BUTTON{number}_PRESSED", 0)
        curses.mousemask(mask if active else 0)
        if active:
            curses.mouseinterval(0)
        if os.name != "nt":
            if active != self.mouse_reporting:
                sequence = "\x1b[?1002h\x1b[?1006h" if active else "\x1b[?1002l\x1b[?1006l"
                print(sequence, end="", flush=True)
                self.mouse_reporting = active
            return
        self.windows_mouse = None
        if active:
            from windows_mouse import WindowsMouse
            try:
                self.windows_mouse = WindowsMouse()
            except OSError:
                pass  # Press and release events are still available through curses.

    def mouse_events(self):
        events = []
        while True:
            try:
                events.append(curses.getmouse())
            except curses.error:
                break
            if os.name == "nt":
                break
        # ncurses can queue several records behind one KEY_MOUSE in reverse order.
        for _, x, y, _, state in reversed(events):
            wheel = next((i for i in range(4)
                          if state & getattr(curses, f"BUTTON{i + 4}_PRESSED", 0)), None)
            if wheel is not None:
                if wheel < 2 and state & getattr(curses, "BUTTON_SHIFT", 0):
                    wheel += 2
                action = WHEEL[wheel]
            elif state & curses.BUTTON1_RELEASED:
                action = "release"
            elif state & getattr(curses, "BUTTON1_TRIPLE_CLICKED", 0):
                action = "triple"
            elif state & getattr(curses, "BUTTON1_DOUBLE_CLICKED", 0):
                action = "double"
            elif state & curses.BUTTON1_CLICKED:
                action = "click"
            elif state & curses.BUTTON1_PRESSED:
                action = "press"
            elif state & getattr(curses, "REPORT_MOUSE_POSITION", 0):
                action = "drag"
            else:
                continue
            yield action, x, y, state

    def scroll(self, direction):
        height, columns = self.screen.getmaxyx()
        body = max(1, self.body_rows(height))
        if direction in ("up", "down"):
            step = -1 if direction == "up" else 1
            self.top = min(max(0, self.top + step), self.scroll_limit(body))
        else:
            editor, _, _ = self.panes(columns)
            room = max(1, editor - 1 - self.gutter_width())
            longest = max((visual_column(line) for line in self.lines[self.top:self.top + body]), default=0)
            step = -8 if direction == "left" else 8
            self.left = min(max(0, self.left + step), max(0, longest - room + room // 2))
        self.browsing = True

    def scroll_limit(self, body):
        return max(0, len(self.lines) - body + body // 2)

    def column_at(self, target):
        """Return the character index at one visual column of the cursor row."""
        column = 0
        for index, char in enumerate(self.lines[self.row]):
            end = column + width(cells(char, column))
            if end > target:
                return index
            column = end
        return len(self.lines[self.row])

    def select_word(self):
        """Select the identifier under the cursor, or the character there."""
        line = self.lines[self.row]
        start = min(self.col, len(line))
        while start and (line[start - 1].isalnum() or line[start - 1] == "_"):
            start -= 1
        end = self.col
        while end < len(line) and (line[end].isalnum() or line[end] == "_"):
            end += 1
        if start == end:
            end = min(len(line), start + 1)
        self.anchor = (self.row, start)
        self.col = end
        self.browsing = True

    def select_line(self):
        self.anchor = (self.row, 0)
        self.col = len(self.lines[self.row])
        self.browsing = True

    def rail_event(self, axis, pointer, track, viewport, total, offset):
        """Handle one press or drag on a scrollbar; returns the new offset."""
        span = scrollbar.thumb(total, viewport, offset, track)
        where = scrollbar.hit(pointer, span)
        if where == "thumb":
            self.rail_drag = (axis, scrollbar.grab_offset(pointer, total, viewport, offset, track))
            return offset
        self.rail_drag = None
        return scrollbar.page_offset(offset, viewport, total, -1 if where == "before" else 1)

    def mouse_event(self, action, x, y, state=0):
        if action in WHEEL:
            height, columns = self.screen.getmaxyx()
            editor, sidebar_left, sidebar_size = self.panes(columns)
            if sidebar_size and x >= sidebar_left:
                step = 3 if action == "up" else -3
                self.sidebar_scroll = max(0, self.sidebar_scroll + step)
                return
            self.scroll(action)
            return
        height, columns = self.screen.getmaxyx()
        editor, sidebar_left, sidebar_size = self.panes(columns)
        span = editor - 1
        body = self.body_rows(height)
        gutter = self.gutter_width()
        room = max(1, span - gutter)
        if columns < 16 or height < 6 or body < 1:
            return
        pressed = action in ("press", "click", "double", "triple")
        if sidebar_size and x >= sidebar_left and pressed:
            self.sidebar_focus = True
            return
        viewport = max(1, body - self.sticky_count)
        if 1 <= y <= body and x == span:
            if pressed:
                self.top = self.rail_event("v", y - 1, body, viewport, len(self.lines), self.top)
                self.browsing = True
            elif action == "drag" and self.rail_drag and self.rail_drag[0] == "v":
                self.top = scrollbar.drag_offset(self.rail_drag[1], y - 1, len(self.lines),
                                                 viewport, body)
                self.browsing = True
            elif action == "release":
                self.rail_drag = None
            return
        if y == height - 3 and gutter <= x < gutter + room:
            longest = max((visual_column(line) for line in self.lines), default=0)
            pointer = x - gutter
            if pressed:
                self.left = self.rail_event("h", pointer, room, room, longest, self.left)
                self.browsing = True
            elif action == "drag" and self.rail_drag and self.rail_drag[0] == "h":
                self.left = scrollbar.drag_offset(self.rail_drag[1], pointer, longest, room, room)
                self.browsing = True
            elif action == "release":
                self.rail_drag = None
            return
        first_text_row = self.sticky_count + 1
        inside = first_text_row <= y <= height - 4
        start = pressed
        if start:
            self.mouse_down = action == "press" and inside
            if not inside:
                return
        elif action == "release":
            self.mouse_down = False
            self.rail_drag = None
            if not self.browsing:
                return
        elif not self.mouse_down:
            return
        if action == "drag":
            if y > height - 4:
                self.top = min(self.top + 1, self.scroll_limit(body))
            elif y < first_text_row:
                self.top = max(0, self.top - 1)
        y = min(height - 4, max(first_text_row, y))
        self.row = min(self.top + y - first_text_row, len(self.lines) - 1)
        self.col = self.column_at(max(0, x - gutter + self.left))
        if start:
            if action == "double":
                self.select_word()
                self.message = ""
                return
            if action == "triple":
                self.select_line()
                self.message = ""
                return
            extending = bool(state & (getattr(curses, "BUTTON_SHIFT", 0) | 16))
            if extending and self.anchor is not None:
                pass
            else:
                self.anchor = (self.row, self.col) if self.mouse_down else None
        self.message = ""
        self.browsing = self.mouse_down

    def mark_index_stale(self):
        self.index_stale = True
        self.index_revision = object()

    def invalidate_syntax(self, row):
        del self.syntax[row:]
        for index in range(row, len(self.bracket_rows)):
            for column, _ in self.bracket_rows[index][0]:
                partner = self.bracket_pairs.pop((index, column), None)
                if partner is not None:
                    self.bracket_pairs.pop(partner, None)
        del self.bracket_rows[row:]
        self.mark_index_stale()

    def index_small_buffer(self):
        # A few local declarations are cheap; use the worker for header discovery
        # and for larger documents.
        if (self.index_stale and self.path.suffix in CODE_FILES and len(self.lines) < 100
                and not any(line.lstrip().startswith("#") and "include" in line for line in self.lines)
                and sum(map(len, self.lines)) < 16000):
            self.symbol_index = SymbolIndex(self.path, tuple(self.lines), scan_headers=False)
            self.index_stale = False

    def begin_index(self):
        future = Future()
        self.index_job = (self.index_revision, future)
        path, lines = self.path, tuple(self.lines)

        def analyze():
            try:
                future.set_result(SymbolIndex(path, lines))
            except Exception as error:
                future.set_exception(error)

        Thread(target=analyze, name="devterm-symbol-index", daemon=True).start()

    def collect_index(self):
        revision, future = self.index_job
        self.index_job = None
        if revision is not self.index_revision:
            return False
        self.index_stale = False
        try:
            self.symbol_index = future.result()
        except Exception as error:
            self.message = f"Index unavailable: {error}"
            return False
        return True

    def ensure_syntax(self, index):
        while len(self.syntax) <= index:
            state = self.syntax[-1][1] if self.syntax else None
            self.syntax.append(lex(self.lines[len(self.syntax)], state))

    def build_brackets(self, last_row):
        if last_row < 0:
            return
        self.ensure_syntax(last_row)
        stack = self.bracket_rows[-1][1] if self.bracket_rows else None
        for row in range(len(self.bracket_rows), last_row + 1):
            marks = []
            line = self.lines[row]
            ignored = iter((start, end) for start, end, kind in self.syntax[row][0]
                           if kind in {"comment", "string"})
            start, end = next(ignored, (len(line), len(line)))
            for token in BRACKETS.finditer(line):
                column = token.start()
                while column >= end:
                    start, end = next(ignored, (len(line), len(line)))
                if start <= column < end:
                    continue
                char = token[0]
                depth = stack[2] + 1 if stack else 0
                if char in BRACKET_CLOSE:
                    if not stack or stack[0] != BRACKET_CLOSE[char]:
                        continue
                    _, position, depth, stack = stack
                    self.bracket_pairs[position] = (row, column)
                    self.bracket_pairs[row, column] = position
                else:
                    stack = (char, (row, column), depth, stack)
                marks.append((column, depth))
            self.bracket_rows.append((marks, stack))

    def paint_brackets(self, y, gutter, room, line, row, pair):
        marks = self.bracket_rows[row][0]
        ascii_line = line.isascii() and line.isprintable()
        column = previous = 0
        start = bisect_left(marks, self.left, key=lambda mark: mark[0]) if ascii_line else 0
        for index in range(start, len(marks)):
            offset, depth = marks[index]
            if ascii_line:
                column = offset
            else:
                for char in line[previous:offset]:
                    column += width(cells(char, column))
                previous = offset
            if column >= self.left + room:
                break
            if column >= self.left:
                attr = self.styles.get(BRACKET_COLORS[depth % len(BRACKET_COLORS)], 0)
                if (row, offset) in pair:
                    attr |= curses.A_REVERSE
                self.screen.addstr(y, gutter + column - self.left, line[offset], attr)

    def sticky_scopes(self, body):
        limit = body // 2
        if not limit or not self.top or self.path.suffix not in CODE_FILES:
            return []
        self.build_brackets(self.top - 1)
        stack = self.bracket_rows[self.top - 1][1]
        scopes = []
        outermost = None
        while stack:
            char, (row, _), _, stack = stack
            if char == "{" and row != outermost:
                outermost = row
                if len(scopes) < limit:
                    scopes.append(row)
        if limit > 1 and scopes and scopes[-1] != outermost:
            scopes[-1] = outermost
        return list(reversed(scopes))

    def panes(self, columns):
        """Return (editor_columns, sidebar_left, sidebar_width) for the current layout."""
        if not self.sidebar_open or columns < SIDEBAR_MINIMUM + 44:
            return columns, None, 0
        size = min(max(SIDEBAR_MINIMUM, round(columns * SIDEBAR_SHARE)), columns - 44)
        return columns - size, columns - size, size

    def body_rows(self, height):
        """Rows available for text: everything above the rail, status and hint bars."""
        return height - 4

    def cursor_column(self):
        return visual_column(self.lines[self.row][:self.col])

    def paint(self, name, weight=0):
        """Return the attribute for one interface colour with optional emphasis."""
        return self.ui.get(name, 0) | weight

    def paint_scrollbars(self, body, span, gutter, room):
        """Draw both rails: dim tracks, one reverse thumb on whichever axis scrolls."""
        if body < 1 or span < gutter + 2 or room < 1:
            return
        viewport = max(1, body - self.sticky_count)
        vertical = scrollbar.thumb(len(self.lines), viewport, self.top, body)
        for offset in range(body):
            inside = vertical is not None and vertical[0] <= offset < vertical[0] + vertical[1]
            attribute = curses.A_REVERSE | curses.A_BOLD if inside else curses.A_DIM
            self.screen.addstr(offset + 1, span, scrollbar.cell(inside), attribute)
        longest = max((visual_column(line) for line in self.lines), default=0)
        horizontal = scrollbar.thumb(longest, room, self.left, room)
        row = self.screen.getmaxyx()[0] - 3
        for offset in range(room):
            inside = horizontal is not None and horizontal[0] <= offset < horizontal[0] + horizontal[1]
            attribute = curses.A_REVERSE | curses.A_BOLD if inside else curses.A_DIM
            self.screen.addstr(row, gutter + offset, scrollbar.cell(inside, vertical=False), attribute)

    def draw(self):
        screen = self.screen
        screen.erase()
        height, columns = screen.getmaxyx()
        editor, sidebar_left, sidebar_size = self.panes(columns)
        span = editor - 1
        if height < 5 or span < 15:
            screen.addstr(0, 0, "Resize terminal"[:max(0, span)])
            screen.refresh()
            return
        if self.mode == "reading":
            self.draw_reading(height, columns)
            return
        body = self.body_rows(height)
        gutter = self.gutter_width()
        room = max(1, span - gutter)
        cursor = self.cursor_column()
        self.top = min(self.top, self.scroll_limit(body))
        if not self.browsing:
            margin = min(5, (body - 1) // 2)
            self.top = min(max(self.top, self.row - body + margin + 1), max(0, self.row - margin))
            self.top = min(self.top, self.scroll_limit(body))
            self.left = max(0, min(cursor, max(self.left, cursor - room + 1)))
        scopes = self.sticky_scopes(body)
        if not self.browsing:
            while scopes:
                visible_rows = body - len(scopes)
                margin = min(5, (visible_rows - 1) // 2)
                top = min(self.scroll_limit(body), self.row - visible_rows + margin + 1)
                if top <= self.top:
                    break
                self.top = top
                scopes = self.sticky_scopes(body)
        self.sticky_count = len(scopes)
        text_rows = body - self.sticky_count
        self.remember_buffer()
        current = f" [{self.path.name}{'*' if self.dirty else ''}]"
        others = [f"{state['path'].name}{'*' if state['dirty'] else ''}"
                  for key, state in self.buffers.items() if key != self.buffer_key]
        self.bar(0, "  ".join([current, *others]), span)
        for y, row in enumerate(scopes, 1):
            number = f"{row + 1:>{gutter - 2}}  " if gutter else ""
            source = self.lines[row]
            screen.addstr(y, 0, number + fit(source, 0, room), curses.A_DIM | curses.A_BOLD)
        names = None
        if self.preferences["highlight"] and self.path.suffix in CODE_FILES:
            self.index_small_buffer()
            names = self.symbol_index.styles
        pair = ()
        if names is not None:
            self.build_brackets(min(len(self.lines) - 1, self.top + text_rows - 1))
            for candidate in ((self.row, self.col), (self.row, self.col - 1)):
                partner = self.bracket_pairs.get(candidate)
                if partner is not None:
                    pair = (candidate, partner)
                    break
        selection = self.selection()
        for y, line in enumerate(self.lines[self.top:self.top + text_rows], self.sticky_count + 1):
            if gutter:
                screen.addstr(y, 0, f"{self.top + y - self.sticky_count:>{gutter - 2}}  ", curses.A_DIM)
            index = self.top + y - self.sticky_count - 1
            self.paint_line(y, gutter, room, line, index, names)
            if names is not None:
                self.paint_brackets(y, gutter, room, line, index, pair)
            if selection:
                self.paint_selection(y, gutter, room, line, index, selection)
        self.paint_scrollbars(body, span, gutter, room)
        self.bar(height - 2, f" {self.row + 1}:{self.col + 1}  {self.message}", span)
        if self.sidebar_focus:
            hints = " Enter Send  Esc Editor  ^C Stop"
        elif self.extended_keys and sys.platform == "darwin":
            hints = " ⌘O Open  ⌘S Save  ⌘B Build  ⌘R Run  ^V Paste  ⌘F Find  F7 Commands"
        else:
            hints = " ^O Open  ^S Save  ^B Build  ^R Run  ^V Paste  F7 Commands  F8 Complete"
        screen.addstr(height - 1, 0, fit(hints, 0, span))
        if sidebar_size:
            self.draw_sidebar(height, body, sidebar_left, sidebar_size)
        if self.palette is not None:
            self.draw_palette(height, span)
        y, x = self.row - self.top + self.sticky_count + 1, gutter + cursor - self.left
        visible = self.sticky_count + 1 <= y <= body and gutter <= x < span
        if sidebar_size and self.sidebar_focus:
            y = height - 2
            x = sidebar_left + min(sidebar_size - 1, text_width("› " + self.sidebar_input))
            visible = True
        if visible != self.cursor_visible:
            try:
                curses.curs_set(int(visible))
            except curses.error:
                pass
            self.cursor_visible = visible
        if visible:
            if not self.sidebar_focus:
                self.draw_matches(y, x, body, span)
            screen.move(y, x)
        screen.refresh()

    def draw_sidebar(self, height, body, left, size):
        """Paint the agent pane: header, transcript tail and composer."""
        if size < 12 or height < 7:
            return
        working = bool(self.agent and self.agent.working)
        state = "working" if working else "ready"
        gap = max(1, size - text_width("Agent") - text_width(state) - 3)
        line = " Agent" + " " * gap + state + " "
        attribute = curses.A_REVERSE | curses.A_BOLD if self.sidebar_focus else curses.A_DIM
        self.screen.addstr(0, left, fit(line, 0, size), attribute)
        log = self.agent.messages if self.agent and self.agent.messages else [
            ("note", "Ask Codex for a change. Enter sends, Escape returns to the editor.")]
        visible = max(1, body - 1)
        painted = transcript_rows(log, max(8, size - 2), 2000)
        end = min(len(painted), max(visible, len(painted) - self.sidebar_scroll))
        start = max(0, end - visible)
        for offset, (text, style) in enumerate(painted[start:end]):
            self.paint_agent_row(1 + offset, left + 1, size - 2, text, style)
        row = height - 2
        prompt = "› " + self.sidebar_input
        visible = fit(prompt, max(0, text_width(prompt) - size + 1), size - 1)
        attribute = curses.A_REVERSE if self.sidebar_focus else curses.A_DIM
        self.screen.addstr(row, left, console_text(visible) + " " * max(0, size - 1 - text_width(visible)), attribute)

    def paint_agent_row(self, y, left, size, text, style):
        if style == "you":
            attribute = curses.A_BOLD
        elif style == "dim":
            attribute = curses.A_DIM
        elif style == "error":
            attribute = self.paint("failure")
        else:
            attribute = 0
        visible = fit(text, 0, size)
        self.screen.addstr(y, left, console_text(visible) + " " * max(0, size - text_width(visible)), attribute)

    def draw_palette(self, height, span):
        """Paint the command palette: one input row, then the matching commands."""
        state = self.palette
        if not state or height < 8 or span < 24:
            return
        size = min(span - 2, PALETTE_WIDTH)
        field = fit("› " + state["query"], 0, size)
        self.screen.addstr(1, 1, field + " " * max(0, size - text_width(field)), curses.A_REVERSE)
        window = min(PALETTE_ROWS, max(1, height - 6))
        first, commands = palette_commands.visible_rows(state["matches"], state["selected"], window)
        for offset, command in enumerate(commands):
            keys = command.keys
            label = fit(command.title, 0, max(1, size - text_width(keys) - 2))
            text = " " + label + " " * max(0, size - text_width(label) - text_width(keys) - 2) + keys + " "
            attribute = curses.A_REVERSE if first + offset == state["selected"] else 0
            self.screen.addstr(2 + offset, 1, fit(text, 0, size), attribute)
        if not commands:
            self.screen.addstr(2, 1, fit(" No command matches that. Esc closes.", 0, size), curses.A_DIM)

    def draw_reading(self, height, columns):
        """Paint reading mode: file tree on the left, preview on the right."""
        state = self.reading
        body = self.body_rows(height)
        tree = min(READING_TREE, max(12, columns // 3))
        preview_left = tree + 2
        preview = max(8, columns - 1 - preview_left)
        focus = state["focus"]
        top, entries = self.reading_tree_rows(body)
        for offset, entry in enumerate(entries):
            y = 1 + offset
            label = "  " * entry.depth + entry.name + ("/" if entry.is_dir else "")
            attribute = self.paint("structure", curses.A_BOLD) if entry.is_dir else 0
            if top + offset == state["cursor"]:
                attribute = curses.A_REVERSE | curses.A_BOLD
            text = fit(label, 0, tree - 1)
            self.screen.addstr(y, 0, text + " " * max(0, tree - 1 - text_width(text)), attribute)
        divider = curses.A_REVERSE | curses.A_BOLD if focus == "tree" else curses.A_DIM
        for y in range(1, body + 1):
            self.screen.addstr(y, tree, scrollbar.VERTICAL_TRACK, divider)
        rows, mode, truncated = self.reading_preview_rows(max(8, preview - 1))
        visible = max(1, body)
        scroll = min(state["scroll"], max(0, len(rows) - visible))
        state["scroll"] = scroll
        for offset in range(visible):
            index = scroll + offset
            if index >= len(rows):
                break
            self.paint_reading_row(1 + offset, preview_left, preview, rows[index])
        rail = scrollbar.thumb(len(rows), visible, scroll, body)
        for offset in range(body):
            inside = rail is not None and rail[0] <= offset < rail[0] + rail[1]
            attribute = curses.A_REVERSE | curses.A_BOLD if inside else curses.A_DIM
            self.screen.addstr(offset + 1, columns - 1, scrollbar.cell(inside), attribute)
        if self.cursor_visible:
            try:
                curses.curs_set(0)
            except curses.error:
                pass
            self.cursor_visible = False
        name = state["path"].name if state["path"] else "No file"
        note = f" {name}  {mode}" + ("  truncated" if truncated else "")
        if self.message:
            note += f"  {self.message}"
        self.bar(height - 2, note, columns - 1)
        hints = " ↑↓ Files  Enter Open  ← Up  Ctrl+O Open path  Tab Focus  Esc Editor"
        self.screen.addstr(height - 1, 0, fit(hints, 0, columns - 1))
        self.screen.refresh()

    def reading_tree_rows(self, body):
        state = self.reading
        entries = state["entries"]
        cursor = min(max(0, state["cursor"]), max(0, len(entries) - 1))
        top = min(max(0, state["tree_top"]), max(0, cursor - body + 1))
        state["tree_top"] = max(0, min(top, cursor))
        return state["tree_top"], entries[state["tree_top"]:state["tree_top"] + body]

    def reading_preview_rows(self, width):
        state = self.reading
        path = state["path"]
        key = (str(path) if path else "", width)
        if state["cache"] == key:
            return state["rows"], state["mode"], state["truncated"]
        if path is None:
            rows, mode, truncated = ["Open a file with Enter or Ctrl+O."], "empty", False
        else:
            try:
                rows, mode, truncated = preview_rows(path, width)
            except OSError as error:
                rows, mode, truncated = [f"Error: {error}"], "empty", False
        state["rows"], state["mode"] = list(rows), mode
        state["truncated"], state["cache"] = truncated, key
        return state["rows"], mode, truncated

    @staticmethod
    def reading_spans(row):
        if isinstance(row, str):
            return [(row, None)]
        return [(str(text), style) for text, style in row]

    def reading_attribute(self, style):
        if style in ("h1", "h2"):
            return self.paint("structure", curses.A_BOLD)
        if style in ("h3", "bold"):
            return curses.A_BOLD
        if style == "italic":
            return getattr(curses, "A_ITALIC", curses.A_DIM)
        if style == "code":
            return self.paint("accent")
        if style == "link":
            return self.paint("link", curses.A_UNDERLINE)
        if style in ("quote", "rule", "bullet", "table", "fence", "fence-lang"):
            return curses.A_DIM
        if style == "error":
            return self.paint("failure")
        if style == "dim":
            return curses.A_DIM
        return 0

    def paint_reading_row(self, y, left, size, row):
        column = 0
        for text, style in self.reading_spans(row):
            if column >= size:
                break
            visible = fit(text, 0, size - column)
            if visible:
                self.screen.addstr(y, left + column, visible, self.reading_attribute(style))
                column += text_width(visible)

    def palette_entries(self):
        """Build the palette catalog; actions are bound to this editor."""
        return [
            palette_commands.Command("new", "New file", "F4", self.new_file, 0),
            palette_commands.Command("open", "Open file…", "^O", self.choose_file, 1),
            palette_commands.Command("open path", "Open a path…", "F2", self.open_prompt, 2),
            palette_commands.Command("save", "Save", "^S", self.save, 3),
            palette_commands.Command("save as", "Save as…", "", self.save_as, 4),
            palette_commands.Command("build", "Build", "^B", self.build_file, 5),
            palette_commands.Command("run", "Run", "^R", self.run_file, 6),
            palette_commands.Command("settings", "Settings", "F6", self.settings, 7),
            palette_commands.Command("find", "Find in file", "^F", self.find_again, 8),
            palette_commands.Command("reading", "Reading mode", "", self.enter_reading, 9),
            palette_commands.Command("chat", "Agent sidebar", "", self.toggle_sidebar, 10),
            palette_commands.Command("agent", "Agent window (codex.cpp)", "", self.agent_window, 11),
            palette_commands.Command("next tab", "Next tab", "^N", self.next_tab, 12),
            palette_commands.Command("previous tab", "Previous tab", "^P", self.previous_tab, 13),
            palette_commands.Command("close tab", "Close tab", "", self.close_buffer, 14),
            palette_commands.Command("copy", "Copy", "^C", self.copy_text, 15),
            palette_commands.Command("paste", "Paste", "^V", self.paste_clipboard, 16),
            palette_commands.Command("select all", "Select all", "^A", self.select_all, 17),
            palette_commands.Command("quit", "Quit", "^Q", self.quit, 18),
        ]

    def open_palette(self):
        self.palette = {"query": "", "matches": self.palette_entries(), "selected": 0}

    def palette_key(self, key):
        """Route one key into the open palette and run the chosen command."""
        state = self.palette
        if key in ("\x1b", "\x03", ("palette",)):
            self.palette = None
            return
        if key in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE, curses.KEY_NPAGE):
            step = {curses.KEY_UP: -1, curses.KEY_DOWN: 1,
                    curses.KEY_PPAGE: -PALETTE_ROWS, curses.KEY_NPAGE: PALETTE_ROWS}[key]
            if state["matches"]:
                state["selected"] = (state["selected"] + step) % len(state["matches"])
            return
        if key in ("\n", "\r", curses.KEY_ENTER):
            if state["matches"]:
                command = state["matches"][min(state["selected"], len(state["matches"]) - 1)]
                self.palette = None
                command.action()
            return
        if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            state["query"] = state["query"][:-1]
        elif isinstance(key, str) and key.isprintable():
            state["query"] += key
        else:
            return
        state["matches"] = palette_commands.rank(state["query"], self.palette_entries())
        state["selected"] = 0

    def select_all(self):
        self.browsing = False
        self.anchor = (0, 0)
        self.row = len(self.lines) - 1
        self.col = len(self.lines[self.row])

    def save_as(self):
        target = self.choose_save_path()
        if target is not None:
            self.path = Path(target).expanduser()
            self.buffer_key = self.path.resolve()
            self.save()

    def build_file(self):
        self.compile(execute=False)

    def run_file(self):
        self.compile(execute=True)

    def find_again(self):
        self.find()

    def next_tab(self):
        self.cycle_buffer(1)

    def previous_tab(self):
        self.cycle_buffer(-1)

    def quit(self):
        if self.quit_editor():
            raise SystemExit(0)

    def close_buffer(self):
        """Close the current tab, keeping every other tab's cursor and edits."""
        key = self.buffer_key
        if self.dirty or self.buffers.get(key, {}).get("dirty"):
            self.activate(key)
            if not self.confirm_leave():
                return
        remaining = [other for other in self.buffers if other != key]
        if not remaining:
            self.buffers.pop(key, None)
            self.new_file()
            self.message = "Closed tab"
            return
        self.activate(remaining[0])
        self.buffers.pop(key, None)
        self.message = "Closed tab"

    def enter_reading(self, path=None):
        """Open reading mode: a file tree on the left, a preview on the right."""
        root = Path.cwd()
        current = getattr(self, "path", None)
        if current is not None and current.parent.is_dir():
            root = current.parent
        target = Path(path).expanduser().resolve() if path is not None else None
        if target is None and current is not None and current.exists():
            target = current
        if target is not None and target.parent.is_dir():
            root = target.parent
        self.reading = {"root": root, "expanded": {root}, "entries": [], "cursor": 0,
                        "tree_top": 0, "scroll": 0, "path": target, "rows": [],
                        "mode": "empty", "truncated": False, "cache": None, "focus": "tree"}
        self.mode = "reading"
        self.sidebar_focus = False
        self.refresh_reading()
        self.message = "Ctrl+O opens any file, Escape returns to the editor"

    def leave_reading(self):
        self.mode = "editor"
        self.reading = None

    def refresh_reading(self):
        state = self.reading
        state["entries"] = list_entries(state["root"], state["expanded"])
        state["cursor"] = min(state["cursor"], max(0, len(state["entries"]) - 1))

    def reading_step(self, step):
        state = self.reading
        if state["entries"]:
            state["cursor"] = min(max(0, state["cursor"] + step), len(state["entries"]) - 1)

    def reading_activate(self):
        state = self.reading
        if not state["entries"]:
            return
        entry = state["entries"][min(state["cursor"], len(state["entries"]) - 1)]
        if entry.is_dir:
            self.reading_toggle()
        else:
            self.reading_open(entry.path)

    def reading_toggle(self):
        state = self.reading
        if not state["entries"]:
            return
        entry = state["entries"][state["cursor"]]
        if not entry.is_dir:
            self.reading_open(entry.path)
            return
        if entry.path in state["expanded"]:
            state["expanded"].discard(entry.path)
        else:
            state["expanded"].add(entry.path)
        self.refresh_reading()

    def reading_open(self, path):
        state = self.reading
        path = Path(path).expanduser().resolve()
        state["path"] = path
        state["scroll"] = 0
        state["cache"] = None
        folder = path.parent
        while True:
            if folder == state["root"]:
                state["expanded"].add(folder)
                break
            if state["root"] in folder.parents:
                state["expanded"].add(folder)
            if folder.parent == folder:
                break
            folder = folder.parent
        self.refresh_reading()
        for index, entry in enumerate(state["entries"]):
            if entry.path == path:
                state["cursor"] = index
                break
        self.message = f"Previewing {path.name}"

    def reading_collapse(self):
        state = self.reading
        if not state["entries"]:
            return
        entry = state["entries"][state["cursor"]]
        if entry.is_dir and entry.path in state["expanded"]:
            state["expanded"].discard(entry.path)
            self.refresh_reading()
            return
        for index, candidate in enumerate(state["entries"]):
            if candidate.path == entry.path.parent:
                state["cursor"] = index
                return

    def reading_key(self, key):
        """Route one key inside reading mode."""
        state = self.reading
        page = self.body_rows(self.screen.getmaxyx()[0])
        if key == "\x1b":
            self.leave_reading()
            return
        if key == "\t":
            state["focus"] = "preview" if state["focus"] == "tree" else "tree"
            return
        if key == "\x0f":
            value = self.prompt("Open file: ")
            if value:
                path = Path(value).expanduser()
                if not path.is_absolute():
                    path = state["root"] / path
                if path.is_file():
                    self.reading_open(path)
                else:
                    self.message = f"No file at {path}"
            return
        if key in ("\n", "\r", curses.KEY_ENTER):
            if state["focus"] == "tree":
                self.reading_activate()
            return
        if state["focus"] == "tree":
            if key == curses.KEY_UP:
                self.reading_step(-1)
            elif key == curses.KEY_DOWN:
                self.reading_step(1)
            elif key == curses.KEY_PPAGE:
                self.reading_step(-page)
            elif key == curses.KEY_NPAGE:
                self.reading_step(page)
            elif key == curses.KEY_RIGHT:
                self.reading_activate()
            elif key == curses.KEY_LEFT:
                self.reading_collapse()
            return
        if key == curses.KEY_UP:
            state["scroll"] = max(0, state["scroll"] - 1)
        elif key == curses.KEY_DOWN:
            state["scroll"] = min(state["scroll"] + 1, max(0, len(state["rows"]) - 1))
        elif key == curses.KEY_PPAGE:
            state["scroll"] = max(0, state["scroll"] - page)
        elif key == curses.KEY_NPAGE:
            state["scroll"] = min(state["scroll"] + page, max(0, len(state["rows"]) - 1))
        elif key == curses.KEY_HOME:
            state["scroll"] = 0
        elif key == curses.KEY_END:
            state["scroll"] = max(0, len(state["rows"]) - 1)

    def toggle_sidebar(self):
        """Show or hide the agent pane, focusing its composer when it opens."""
        if self.agent is None:
            self.agent = AgentSession()
        self.sidebar_open = not self.sidebar_open
        self.sidebar_focus = self.sidebar_open
        if self.sidebar_open and not self.agent.messages:
            self.agent.add("note", f"Working in {Path.cwd()}")
        self.message = "Agent sidebar open" if self.sidebar_open else ""

    def focus_sidebar(self):
        if self.agent is None:
            self.agent = AgentSession()
        self.sidebar_open = True
        self.sidebar_focus = True
        if not self.agent.messages:
            self.agent.add("note", f"Working in {Path.cwd()}")

    def sidebar_send(self):
        text = self.sidebar_input.strip()
        if not text:
            return
        self.poll_agent()
        if not self.agent.start(text, self.agent_root()):
            return
        self.sidebar_input = ""
        self.agent.add("you", text)
        self.message = "Codex is working. Ctrl+C cancels."

    def poll_agent(self):
        """Move agent output into the transcript, reporting whether anything arrived."""
        return self.agent is not None and self.agent.poll()

    def sidebar_key(self, key):
        """Route one key into the agent pane."""
        agent = self.agent
        if key == ("sidebar",):
            self.toggle_sidebar()
            return
        if key in (("clipboard",), "\x16"):
            self.sidebar_input += " ".join((read_clipboard() or "").splitlines())
            return
        if key == "\x1b":
            self.sidebar_focus = False
            return
        if key == "\x03":
            if agent is not None and agent.working:
                agent.cancel()
            return
        if key in ("\n", "\r", curses.KEY_ENTER):
            self.sidebar_send()
            return
        if key == ("paste",):
            self.sidebar_input += "".join(char for char in self.read_paste()
                                          if char.isprintable() or char == " ")
            return
        if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            self.sidebar_input = self.sidebar_input[:-1]
        elif isinstance(key, str) and key.isprintable():
            self.sidebar_input += key

    def agent_root(self):
        return self.path.parent if self.path.parent.is_dir() else Path.cwd()

    def agent_window(self):
        """Hand the terminal to the codex.cpp agent, then repaint the editor."""
        binary = resolve_codex()
        if binary is None:
            self.message = MISSING
            return
        root = self.agent_root()
        curses.def_prog_mode()
        self.mouse_mode(False)
        self.keyboard_mode(False)
        self.paste_mode(False)
        curses.endwin()
        try:
            print(f"codex.cpp is rooted at {root}. Leave it to return to the editor.")
            subprocess.call([binary, "--root", str(root)])
        except OSError as error:
            print(f"Could not start codex.cpp: {error}")
        finally:
            try:
                input("Press Enter to return to the editor...")
            except (EOFError, KeyboardInterrupt):
                pass
            curses.reset_prog_mode()
            self.screen.clearok(True)
            self.mouse_mode(True)
            self.paste_mode(True)
            self.keyboard_mode(True)
            self.draw()

    def paste_clipboard(self):
        """Paste the system clipboard as a single edit."""
        text = read_clipboard()
        if text is None:
            self.message = "Clipboard unavailable. Use the terminal's own paste shortcut."
            return
        if not self.insert_text(text):
            return
        rows = text.count("\n") + 1
        self.message = f"Pasted {rows} line{'s' if rows != 1 else ''}"

    def insert_text(self, text):
        """Insert a block of text as one edit, preserving newlines and tabs."""
        source = text.replace("\r\n", "\n").replace("\r", "\n")
        source = "".join(char for char in source if char.isprintable() or char in "\t\n")
        if not source:
            return False
        self.delete_selection()
        line = self.lines[self.row]
        tail = line[self.col:]
        parts = source.split("\n")
        parts[0] = line[:self.col] + parts[0]
        parts[-1] += tail
        self.lines[self.row:self.row + 1] = parts
        self.invalidate_syntax(self.row)
        self.row += len(parts) - 1
        self.col = len(parts[-1]) - len(tail)
        self.dirty = True
        self.message = ""
        return True

    def read_burst(self, first):
        """Collect the rest of a paste burst so it lands as one edit."""
        parts = [first]
        length = len(first)
        while length < self.burst_limit:
            try:
                key = self.read_terminal_key(BURST_TIMEOUT)
            except curses.error:
                break
            if not isinstance(key, str) or not key.isprintable():
                # Tab is a completion trigger, never text inside a burst.
                self.unread(key)
                break
            parts.append(key)
            length += len(key)
        return "".join(parts)

    @staticmethod
    def unread(key):
        try:
            curses.unget_wch(key) if isinstance(key, str) else curses.ungetch(key)
        except (curses.error, TypeError):
            pass

    def draw_matches(self, y, x, body, span):
        if not self.matches:
            return
        below, above = body - y, y - 1 - self.sticky_count
        count = min(6, len(self.matches), max(below, above))
        if count == 0:
            return
        start = max(0, self.selected - count + 1)
        rows = self.matches[start:start + count]
        first = y + 1 if below >= count else y - count
        size = min(span, max(width(label) for label, *_ in rows) + 7)
        left = min(x, span - size)
        for offset, (label, kind, _, _) in enumerate(rows):
            line = fit(f" {kind:>3}  {label}", 0, size)
            selected = start + offset == self.selected
            attr = curses.A_REVERSE if selected else curses.A_NORMAL
            self.screen.addstr(first + offset, left, line + " " * (size - width(line)), attr)

    def paint_line(self, y, gutter, room, line, index, names):
        self.ensure_syntax(index)
        spans = self.syntax[index][0]
        if names is not None:
            if self.paint_index is not self.symbol_index:
                self.paint_index = self.symbol_index
                self.visible_spans.clear()
            state = self.syntax[index - 1][1] if index else None
            key = (line, state)
            if key not in self.visible_spans:
                if len(self.visible_spans) >= 256:
                    self.visible_spans.clear()
                self.visible_spans[key] = lex(line, state, names)[0]
            spans = self.visible_spans[key]
        if line.isascii() and line.isprintable():
            self.paint_ascii_line(y, gutter, room, line, spans)
            return
        start = column = 0
        for left, right, style in [*spans, (len(line), len(line), None)]:
            attr = self.styles.get(style, 0) if self.preferences["highlight"] else 0
            for segment, attr in ((line[start:left], 0), (line[left:right], attr)):
                if column >= self.left + room:
                    return
                rendered = fit(segment, self.left, room, column)
                if rendered:
                    self.screen.addstr(y, gutter + max(0, column - self.left), console_text(rendered), attr)
                for char in segment:
                    column += width(cells(char, column))
            start = right

    def paint_ascii_line(self, y, gutter, room, line, spans):
        left = self.left
        edge = left + room
        visible = line[left:edge]
        if not visible:
            return
        self.screen.addstr(y, gutter, visible)
        if not self.preferences["highlight"]:
            return
        start = bisect_right(spans, left, key=lambda span: span[1])
        for index in range(start, len(spans)):
            first, last, style = spans[index]
            if first >= edge:
                break
            first, last = max(first, left), min(last, edge)
            attr = self.styles.get(style, 0)
            if attr and first < last:
                self.screen.addstr(y, gutter + first - left, line[first:last], attr)

    def selection(self):
        cursor = (self.row, self.col)
        if self.anchor is not None and self.anchor != cursor:
            return sorted((self.anchor, cursor))
        return None

    def paint_selection(self, y, gutter, room, line, row, selection):
        (first, start), (last, end) = selection
        if not first <= row <= last:
            return
        start = start if row == first else 0
        selected = line[start:end] if row == last else line[start:] + " "
        column = 0
        for char in line[:start]:
            column += width(cells(char, column))
        visible = fit(selected, self.left, room, column)
        if visible:
            self.screen.addstr(y, gutter + max(0, column - self.left), console_text(visible), curses.A_REVERSE)

    def copy_text(self):
        selection = self.selection()
        if selection:
            (first, start), (last, end) = selection
            rows = self.lines[first:last + 1]
            rows[-1] = rows[-1][:end]
            rows[0] = rows[0][start:]
            value = "\n".join(rows)
        else:
            value = self.lines[self.row]
            if self.row + 1 < len(self.lines):
                value += "\n"
        label = "Selection" if selection else "Line"
        if write_clipboard(value):
            self.message = f"{label} copied"
        else:
            print(osc52(value), end="", flush=True)
            self.message = f"{label} sent to the terminal clipboard"

    def delete_selection(self):
        selection = self.selection()
        self.anchor = None
        if not selection:
            return False
        (first, start), (last, end) = selection
        self.lines[first:last + 1] = [self.lines[first][:start] + self.lines[last][end:]]
        self.row, self.col = first, start
        self.invalidate_syntax(first)
        self.dirty = True
        self.message = ""
        return True

    def bar(self, row, text, span):
        visible = fit(text, 0, span)
        self.screen.addstr(row, 0, visible + " " * (span - width(visible)), curses.A_REVERSE)

    def prompt(self, label, *, initial=""):
        value = initial
        while True:
            height, columns = self.screen.getmaxyx()
            span = columns - 1
            preview = label + value
            visible = fit(preview, max(0, width(preview) - span + 1), span)
            self.bar(height - 1, visible, span)
            self.screen.move(height - 1, min(width(visible), span))
            self.screen.refresh()
            key = self.read_key()
            if key == ("paste",):
                value += "".join(char for char in self.read_paste() if char.isprintable())
            elif key in ("\n", "\r", curses.KEY_ENTER):
                return value
            if key in ("\x1b", "\x03"):
                return None
            if key == "\x15":
                value = ""
                continue
            if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                value = value[:-1]
            elif isinstance(key, str) and key.isprintable():
                value += key

    def confirm_leave(self):
        if not self.dirty:
            return True
        choice = (self.prompt(f"Unsaved changes in {self.path.name}. Save? [y/n/Esc] ") or "").lower()
        return choice == "n" or (choice == "y" and self.save())

    def settings(self):
        fields = {"compile_flags": ("Compiler flags", "-O2 -Iinclude"),
                  "link_flags": ("Linker flags", "-lm")}
        names = [*fields, *OPTIONS]
        selected = top = 0
        while True:
            self.draw()
            height, columns = self.screen.getmaxyx()
            if height < 5 or columns < 20:
                self.message = "Resize terminal to open settings"
                return
            span = columns - 1
            count = height - 2
            top = min(selected, max(top, selected - count + 1))
            self.bar(0, " Settings", span)
            for row in range(1, height - 1):
                self.screen.addstr(row, 0, " " * span)
            for row, name in enumerate(names[top:top + count], 1):
                if name in fields:
                    text = f" {fields[name][0]}  [current file]"
                else:
                    label, _ = OPTIONS[name]
                    value = self.preferences[name]
                    display = ("On" if value else "Off") if isinstance(value, bool) else str(value)
                    text = f" {label} [{display}]"
                if top + row - 1 == selected:
                    self.bar(row, text, span)
                else:
                    self.screen.addstr(row, 0, fit(text, 0, span))
            self.bar(height - 1, " Up/Down or Tab   Enter or click to change   Esc back", span)
            self.screen.refresh()
            key = self.read_key()
            if key in ("\x1b", "\x03"):
                return
            if key in (curses.KEY_UP, curses.KEY_DOWN, "\t", curses.KEY_BTAB):
                step = -1 if key in (curses.KEY_UP, curses.KEY_BTAB) else 1
                selected = (selected + step) % len(names)
                continue
            events = list(self.mouse_events()) if key == curses.KEY_MOUSE else (
                [key[1:]] if isinstance(key, tuple) and key[0] == "mouse" else []
            )
            clicked = next((event[2] for event in events
                            if event[0] in {"press", "click"}
                            and 1 <= event[2] <= min(count, len(names) - top)), None)
            if clicked is not None:
                selected = top + clicked - 1
            elif key not in ("\r", "\n", " ", curses.KEY_ENTER):
                continue
            name = names[selected]
            if name in fields:
                self.edit_build_flags(name, *fields[name])
                return
            value = self.preferences[name]
            if isinstance(value, bool):
                replacement = not value
            else:
                choice = self.prompt("Spaces per indentation level (1-8): ", initial=str(value))
                if choice not in {str(n) for n in range(1, 9)}:
                    continue
                replacement = int(choice)
            updated = {**self.preferences, name: replacement}
            save_preferences(updated)
            self.preferences = updated
            if name == "mouse":
                self.mouse_mode(True)
            self.message = "Editor settings saved"

    def edit_build_flags(self, name, label, example):
        if isinstance(self.buffer_key, int) or self.path.suffix not in C_SOURCES | CPP_SOURCES:
            self.message = "Open or save a C or C++ file before setting its build flags"
            return
        options = file_build_options(self.path)
        current = shlex.join(options.get(name, []))
        value = self.prompt(f"Extra {label.lower()} (e.g. {example}; Ctrl+U clears): ", initial=current)
        if value is not None:
            options[name] = shlex.split(value)
            save_file_build_options(self.path, options)
            self.mark_index_stale()
            self.message = "Build settings saved for current file"

    def compile(self, execute):
        if self.path.suffix not in C_SOURCES | CPP_SOURCES:
            self.message = "Open a C or C++ source file to build"
            return
        if isinstance(self.buffer_key, int) or not self.path.exists() or self.dirty:
            if not self.save():
                return
        if self.path.suffix not in C_SOURCES | CPP_SOURCES:
            self.message = "Save with a C or C++ extension to build"
            return

        curses.def_prog_mode()
        self.mouse_mode(False)
        self.keyboard_mode(False)
        self.paste_mode(False)
        curses.endwin()
        try:
            if execute:
                self.message = f"Program exited ({run(self.path, single_file=True)})"
            else:
                build(self.path, single_file=True)
                self.message = "Build succeeded"
            print(f"\n{self.message}")
        except KeyboardInterrupt:
            self.message = "Interrupted"
        except (BuildError, OSError, ValueError) as error:
            self.message = str(error)
            print(self.message)
        finally:
            try:
                input("\nPress Enter to return to the editor...")
            except (EOFError, KeyboardInterrupt):
                pass
            curses.reset_prog_mode()
            self.screen.clearok(True)
            self.draw()
            self.mouse_mode(True)
            self.paste_mode(True)
            self.keyboard_mode(True)

    def paste_mode(self, enabled):
        if os.name != "nt":
            print("\x1b[?2004h" if enabled else "\x1b[?2004l", end="", flush=True)

    def read_paste(self):
        characters = []
        while True:
            key = self.screen.get_wch()
            if isinstance(key, str):
                characters.append(key)
                if characters[-len(PASTE_END):] == list(PASTE_END):
                    return "".join(characters[:-len(PASTE_END)])

    def insert_paste(self, text):
        self.insert_text(text)

    def code_context(self, line, column):
        self.ensure_syntax(self.row - 1)
        previous_state = self.syntax[self.row - 1][1] if self.row else None
        spans, state = lex(line, previous_state)
        if state and column == len(line):
            return False
        for start, end, style in spans:
            if style in {"comment", "string"} and start < column < end:
                return False
            if style == "comment" and column == end and line[start:start + 2] == "//":
                return False
        return True

    def complete_identifier(self):
        self.matches = []
        self.selected = 0
        if self.path.suffix not in CODE_FILES or self.selection():
            return
        line = self.lines[self.row]
        self.index_small_buffer()
        self.prefix_length, self.matches = candidates(
            line[:self.col], line[self.col:], self.path, self.lines,
            self.code_context(line, self.col), self.row, self.completion_history, self.symbol_index,
        )

    def accept_completion(self):
        _, kind, text, closing = self.matches[self.selected]
        self.completion_history[text] = self.completion_history.get(text, 0) + 1
        line = self.lines[self.row]
        start = self.col - self.prefix_length
        suffix = line[self.col:]
        self.lines[self.row] = line[:start] + text + closing + suffix
        self.col = start + len(text)
        if kind == "hdr":
            self.col += len(closing) or 1
        self.matches = []
        self.invalidate_syntax(self.row)
        self.dirty = True
        self.message = ""

    def new_line(self, before, after, smart):
        indent = before[:len(before) - len(before.lstrip(" \t"))] if self.preferences["indent"] else ""
        lines = [before, indent + after]
        cursor_indent = indent
        if self.preferences["indent"] and smart and before.rstrip().endswith("{"):
            unit = "\t" if "\t" in indent and not self.preferences["soft_tabs"] else " " * self.preferences["indent_width"]
            cursor_indent += unit
            if after.lstrip().startswith("}"):
                lines = [before.rstrip(), cursor_indent, indent + after.lstrip()]
            else:
                lines[1] = cursor_indent + after
        self.lines[self.row:self.row + 1] = lines
        self.row += 1
        self.col = len(cursor_indent)

    def keyboard_mode(self, enabled):
        if self.extended_keys:
            print("\x1b[>1u" if enabled else "\x1b[<1u", end="", flush=True)

    def decode_csi(self, sequence):
        if sequence.startswith("<") and sequence[-1:] in "Mm":
            fields = sequence[1:-1].split(";")
            if len(fields) == 3 and all(field.isdecimal() for field in fields):
                button, x, y = map(int, fields)
                if button & 64 and not button & 128:
                    direction = button & 3
                    if direction < 2 and button & 4:
                        direction += 2
                    return "mouse", WHEEL[direction], x - 1, y - 1
                if not button & (64 | 3):
                    action = "release" if sequence.endswith("m") else "drag" if button & 32 else "press"
                    return "mouse", action, x - 1, y - 1
            return ("ignored-key",)
        if sequence.startswith("27;") and sequence.endswith("~"):
            fields = sequence[3:-1].split(";")
            if len(fields) == 2 and all(field.isdigit() for field in fields):
                modifier, code = (int(field) for field in fields)
                action = self.chord(code, (modifier - 1) & 63)
                if action != ("ignored-key",):
                    return action
            return "\x1b"
        if sequence == "200~":
            return ("paste",)
        if ";" in sequence and sequence[-1:] in "CDHF":
            base, modifier = sequence[:-1].split(";", 1)
            bits = modifier.split(":", 1)[0]
            if base == "1" and bits.isdigit():
                flags = (int(bits) - 1) & 63
                if flags & (8 | 32) and sequence[-1] in "CD":
                    return (curses.KEY_SHOME if sequence[-1] == "D" else curses.KEY_SEND) if flags & 1 else (
                        curses.KEY_HOME if sequence[-1] == "D" else curses.KEY_END
                    )
                sequence = f"1;{flags + 1}{sequence[-1]}"
        if sequence in CSI_KEYS:
            return CSI_KEYS[sequence]
        if not sequence.endswith("u"):
            return "\x1b"
        parameters = sequence[:-1]
        if parameters.startswith("?") and parameters[1:].isdigit():
            return ("keyboard-supported",)
        code, _, modifier = parameters.partition(";")
        modifier = modifier.split(":", 1)[0]
        if not code.isdigit() or (modifier and not modifier.isdigit()):
            return "\x1b"
        value = int(code)
        flags = (int(modifier or "1") - 1) & 63
        if flags & 4 and flags & 1 and value not in NAVIGATION_CODES:
            return self.chord(value, flags)
        if value in NAVIGATION_CODES:
            return self.decode_csi(f"1;{flags + 1}{NAVIGATION_CODES[value]}") if flags else CSI_KEYS[NAVIGATION_CODES[value]]
        if flags in (8, 32) and value <= 0x10FFFF:
            return COMMAND_KEYS.get(chr(value), ("ignored-key",))
        if flags == 4 and (value == 32 or ord("a") <= value <= ord("z")):
            return chr(value & 31)
        if flags in (0, 1) and 0 <= value <= 0x10FFFF:
            return chr(value)
        return ("ignored-key",)

    @staticmethod
    def chord(value, flags):
        """Map Ctrl+Shift+<letter> to the command DevTerm gives it."""
        if not flags & 1 or not 0 <= value <= 0x10FFFF:
            return ("ignored-key",)
        action = COMMAND_CHORDS.get(chr(value).lower())
        return (action,) if action else ("ignored-key",)

    def read_key(self, timeout_ms=-1):
        while True:
            key = self.read_terminal_key(timeout_ms)
            if key == ("keyboard-supported",):
                if self.waiting_for_keys:
                    self.waiting_for_keys = False
                    self.extended_keys = True
                    self.keyboard_mode(True)
                    self.draw()
            elif key != ("ignored-key",):
                return key

    def read_console_key(self, timeout_ms):
        if self.windows_mouse is None:
            self.screen.timeout(timeout_ms)
            try:
                return self.screen.get_wch()
            finally:
                self.screen.timeout(-1)
        deadline = time.monotonic() + timeout_ms / 1000 if timeout_ms >= 0 else None
        self.screen.timeout(0)
        try:
            while True:
                try:
                    event = self.windows_mouse.poll()
                except OSError:
                    self.windows_mouse = None
                    break
                if event is not None:
                    return event
                try:
                    return self.screen.get_wch()
                except curses.error:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise
                    self.windows_mouse.wait(self.windows_mouse.handle, 25)
        finally:
            self.screen.timeout(-1)
        return self.screen.get_wch()

    def read_terminal_key(self, timeout_ms=-1):
        key = self.read_console_key(timeout_ms)
        if key != "\x1b":
            return key
        self.screen.timeout(40)
        try:
            following = self.screen.get_wch()
            if following == "\x1b":
                curses.unget_wch(following)
                return key
            if following == "[":
                suffix = []
                for _ in range(16):
                    character = self.screen.get_wch()
                    if not isinstance(character, str):
                        return character
                    suffix.append(character)
                    if character.isalpha() or character == "~":
                        break
                return self.decode_csi("".join(suffix))
        except curses.error:
            return key
        finally:
            self.screen.timeout(-1)
        return COMMAND_KEYS.get(following, following)

    def edit(self, key):
        self.browsing = False
        if key in (curses.KEY_BACKSPACE, "\x7f", "\b", curses.KEY_DC):
            if self.delete_selection():
                return
        elif key == curses.KEY_ENTER or (
            isinstance(key, str) and (key.isprintable() or key in "\t\r\n")
        ):
            self.delete_selection()
        changed_row = self.row
        line = self.lines[self.row]
        before, after = line[:self.col], line[self.col:]
        is_code = self.path.suffix in CODE_FILES
        if key in ("\n", "\r", curses.KEY_ENTER):
            smart = is_code and self.code_context(line, len(before.rstrip()))
            self.new_line(before, after, smart)
        elif key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            if self.col:
                if (self.preferences["pairs"] and is_code and (
                        PAIRS.get(before[-1]) == after[:1] or
                        (before.endswith("<") and after.startswith(">") and HEADER_START.fullmatch(before[:-1])))
                        and self.code_context(line, self.col - 1)):
                    length = 1
                    if before.endswith("{") and after.startswith("};") and TYPE_DEFINITION.fullmatch(before[:-1]):
                        length = 2
                    after = after[length:]
                self.lines[self.row] = before[:-1] + after
                self.col -= 1
            elif self.row:
                previous = self.lines[self.row - 1]
                self.lines[self.row - 1:self.row + 1] = [previous + line]
                self.row -= 1
                self.col = len(previous)
            else:
                return
        elif key == curses.KEY_DC:
            if after:
                self.lines[self.row] = before + after[1:]
            elif self.row + 1 < len(self.lines):
                self.lines[self.row:self.row + 2] = [line + self.lines[self.row + 1]]
            else:
                return
        elif isinstance(key, str) and (key.isprintable() or key == "\t"):
            escaped_quote = key in {"'", '"'} and (len(before) - len(before.rstrip("\\"))) % 2
            if self.preferences["pairs"] and is_code and after.startswith(key):
                if ((key in CLOSERS and not escaped_quote)
                        or (key == ">" and HEADER_BODY.fullmatch(before))
                        or (key == ";" and before.endswith("}"))):
                    self.col += 1
                    return
            closing = ""
            if (self.preferences["pairs"] and is_code and key == "<" and HEADER_START.fullmatch(before)
                    and (not after or after.isspace()) and self.code_context(line, self.col)):
                closing = ">"
            elif (self.preferences["pairs"] and is_code and key in PAIRS and not escaped_quote
                    and (not after or after[0].isspace() or after[0] in ")]};,")
                    and (key != "'" or not before or not before[-1].isalnum())
                    and self.code_context(line, self.col)):
                closing = PAIRS[key]
                if key == "{" and TYPE_DEFINITION.fullmatch(before) and not after.lstrip().startswith(";"):
                    closing += ";"
            insertion = key
            if key == "\t" and self.preferences["soft_tabs"]:
                visual = len(before.expandtabs(4))
                stop = self.preferences["indent_width"]
                insertion = " " * (stop - visual % stop)
            self.lines[self.row] = before + insertion + closing + after
            self.col += len(insertion)
        else:
            return
        self.invalidate_syntax(min(changed_row, self.row))
        self.dirty = True
        self.message = ""

    def move(self, key):
        self.browsing = False
        length = len(self.lines[self.row])
        if key == curses.KEY_LEFT:
            if self.col:
                self.col -= 1
            elif self.row:
                self.row -= 1
                self.col = len(self.lines[self.row])
        elif key == curses.KEY_RIGHT:
            if self.col < length:
                self.col += 1
            elif self.row + 1 < len(self.lines):
                self.row += 1
                self.col = 0
        elif key == curses.KEY_HOME:
            line = self.lines[self.row]
            content = line.lstrip(" \t")
            start = len(line) - len(content) if content else 0
            self.col = 0 if self.col == start else start
        elif key == curses.KEY_END:
            self.col = length
        else:
            page = max(1, self.screen.getmaxyx()[0] - 3)
            offset = {curses.KEY_UP: -1, curses.KEY_DOWN: 1,
                      curses.KEY_PPAGE: -page, curses.KEY_NPAGE: page}[key]
            self.row = min(len(self.lines) - 1, max(0, self.row + offset))
            self.col = min(self.col, len(self.lines[self.row]))

    def loop(self):
        self.draw()
        self.mouse_mode(True)
        self.paste_mode(True)
        if os.name != "nt":
            self.waiting_for_keys = True
            print("\x1b[?u", end="", flush=True)
        try:
            self.read_commands()
        finally:
            self.mouse_mode(False)
            self.keyboard_mode(False)
            self.paste_mode(False)
            if self.agent is not None:
                self.agent.close()

    def read_commands(self):
        motion = {curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_UP, curses.KEY_DOWN,
                  curses.KEY_HOME, curses.KEY_END, curses.KEY_PPAGE, curses.KEY_NPAGE}
        refresh_completion = False
        redraw = True
        while True:
            if redraw:
                self.draw()
            redraw = True
            if self.index_job and self.index_job[1].done():
                if self.collect_index() and refresh_completion:
                    self.complete_identifier()
                self.draw()
            if self.sidebar_open and self.poll_agent():
                self.draw()
            if self.palette is not None:
                self.palette_key(self.read_key())
                continue
            if self.mode == "reading":
                self.reading_key(self.read_key())
                continue
            if self.sidebar_focus:
                working = self.agent is not None and self.agent.working
                try:
                    key = self.read_key(120 if working else -1)
                except curses.error:
                    if not working:
                        raise
                    redraw = False
                    continue
                self.sidebar_key(key)
                continue
            pending = self.index_stale and self.path.suffix in CODE_FILES and (
                self.preferences["highlight"] or self.preferences["completion"] or refresh_completion
            )
            waiting = self.sidebar_open and self.agent is not None and self.agent.working
            if pending or self.index_job:
                try:
                    key = self.read_key(30 if self.index_job else 120)
                except curses.error:
                    if pending and self.index_job is None:
                        self.begin_index()
                    redraw = False
                    continue
            elif waiting:
                try:
                    key = self.read_key(120)
                except curses.error:
                    continue
            else:
                key = self.read_key()
            refresh_completion = False
            if self.matches:
                if key in (curses.KEY_UP, curses.KEY_DOWN):
                    step = -1 if key == curses.KEY_UP else 1
                    self.selected = (self.selected + step) % len(self.matches)
                    continue
                if key in ("\t", "\r", "\n", curses.KEY_ENTER):
                    self.accept_completion()
                    continue
                self.matches = []
            if key == ("paste",):
                self.browsing = False
                pasted = self.read_paste()
                self.insert_paste(pasted)
            elif key == curses.KEY_MOUSE:
                for event in self.mouse_events():
                    self.mouse_event(*event)
            elif isinstance(key, tuple) and key[0] == "mouse":
                self.mouse_event(*key[1:])
            elif key in (("palette",), curses.KEY_F7):
                self.open_palette()
            elif key == ("sidebar",):
                self.toggle_sidebar()
            elif key == ("agent",):
                self.agent_window()
            elif key in (("clipboard",), "\x16"):
                self.browsing = False
                self.paste_clipboard()
            elif key == ("save",):
                self.save()
            elif key == ("open",):
                self.choose_file()
            elif key == ("build",):
                self.compile(execute=False)
            elif key == ("run",):
                self.compile(execute=True)
            elif key == ("find",):
                self.find()
            elif key == ("new",):
                self.new_file()
            elif key == "\x11":
                if self.quit_editor():
                    return
            elif key in ("\x0e", "\x10"):
                self.cycle_buffer(1 if key == "\x0e" else -1)
            elif key in ("\x06", curses.KEY_F3):
                self.find(again=key == curses.KEY_F3)
            elif key == "\x0f":
                self.choose_file()
            elif key == curses.KEY_F2:
                self.open_prompt()
            elif key == curses.KEY_F4:
                self.new_file()
            elif key == "\x13":
                self.save()
            elif key == "\x03":
                self.copy_text()
            elif key == "\x01":
                self.browsing = False
                self.anchor = (0, 0)
                self.row = len(self.lines) - 1
                self.col = len(self.lines[self.row])
            elif key in (curses.KEY_F5, curses.KEY_F9, "\x02", "\x12"):
                self.compile(execute=key in (curses.KEY_F5, "\x12"))
            elif key in ("\0", curses.KEY_F8):
                self.complete_identifier()
                refresh_completion = True
            elif key == curses.KEY_F6:
                try:
                    self.settings()
                except (BuildError, OSError, ValueError) as error:
                    self.message = f"Settings: {error}"
            elif key in SELECT_MOTION:
                if self.anchor is None:
                    self.anchor = (self.row, self.col)
                self.move(SELECT_MOTION[key])
            elif key in motion:
                selection = self.selection()
                self.anchor = None
                if selection and key in (curses.KEY_LEFT, curses.KEY_RIGHT):
                    self.row, self.col = selection[key == curses.KEY_RIGHT]
                else:
                    self.move(key)
            elif key == "\x1b":
                self.anchor = None
            else:
                burst = self.read_burst(key) if isinstance(key, str) and key.isprintable() else key
                length = len(burst) if isinstance(burst, str) else 1
                if 1 < length <= BURST_REPLAY:
                    # A short run is typing: replay it key by key so pairing,
                    # indent and completion see exactly the old sequence.
                    self.browsing = False
                    for character in burst:
                        if self.matches:
                            self.matches = []
                        self.edit(character)
                        if (self.preferences["completion"]
                                and (character.isalnum() or character in "_#<\"/")):
                            self.complete_identifier()
                            refresh_completion = True
                        self.draw()
                    continue
                if length > BURST_BULK:
                    # A huge run is a paste: one edit, one repaint.
                    self.browsing = False
                    self.insert_text(burst)
                    continue
                if length > BURST_REPLAY:
                    # A long run still gets pairing, indent and tab rules,
                    # but one repaint instead of one per character.
                    self.browsing = False
                    for character in burst:
                        self.edit(character)
                    self.draw()
                    continue
                self.edit(key)
                if (self.preferences["completion"] and isinstance(key, str)
                        and (key.isalnum() or key in "_#<\"/")):
                    self.complete_identifier()
                    refresh_completion = True


def open_reading(screen, path):
    editor = Editor(screen, path)
    editor.enter_reading()
    editor.loop()


def open_chat(screen, path):
    editor = Editor(screen, path)
    editor.focus_sidebar()
    editor.loop()


def open_editor(screen, path):
    editor = Editor(screen, path)
    editor.open_palette()
    editor.loop()


def agent_window(path):
    binary = resolve_codex()
    if binary is None:
        print(f"devterm: {MISSING}", file=sys.stderr)
        return 1
    root = path.parent if path is not None and path.parent.is_dir() else Path.cwd()
    return subprocess.call([binary, "--root", str(root)])


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        epilog="Bare commands: devterm reading [path], devterm chat [file], "
               "devterm agent, devterm palette.",
    )
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument("--version", action="version", version=f"DevTerm v{VERSION}(build {BUILD})")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--build", action="store_true", help="build without opening the editor")
    actions.add_argument("--run", action="store_true", help="build and run without opening the editor")
    actions.add_argument("--agent", action="store_true", help="open the codex.cpp agent window")
    parser.add_argument("--chat", action="store_true", help="open the editor with the agent sidebar")
    parser.add_argument("--reading", nargs="?", const="", default=None, metavar="PATH",
                        help="open reading mode, optionally on a file or folder")
    options = parser.parse_args()
    palette = False
    word = str(options.file) if options.file is not None else ""
    if word in COMMAND_WORDS and not options.file.exists():
        options.file = None
        if word == "reading":
            options.reading = ""
        elif word == "chat":
            options.chat = True
        elif word == "agent":
            options.agent = True
        else:
            palette = True
    try:
        if options.run:
            return run(options.file or Path("main.cpp"))
        if options.build:
            build(options.file or Path("main.cpp"))
        elif options.agent:
            return agent_window(options.file)
        elif options.reading is not None:
            target = Path(options.reading) if options.reading else options.file
            curses.wrapper(lambda screen: open_reading(screen, target))
        elif options.chat:
            curses.wrapper(lambda screen: open_chat(screen, options.file))
        elif palette:
            curses.wrapper(lambda screen: open_editor(screen, options.file))
        else:
            curses.wrapper(lambda screen: Editor(screen, options.file).loop())
        return 0
    except (BuildError, OSError, ValueError, curses.error) as error:
        parser.exit(1, f"devterm: {error}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
