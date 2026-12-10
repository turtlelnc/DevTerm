#!/usr/bin/env python3
"""A small full-screen terminal editor for single-file C and C++ programs."""
import argparse
import base64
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

PAIRS = {"(": ")", "[": "]", "{": "}", '"': '"', "'": "'"}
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
PASTE_END = "\x1b[201~"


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
            elif state & curses.BUTTON1_CLICKED:
                action = "click"
            elif state & curses.BUTTON1_PRESSED:
                action = "press"
            elif state & getattr(curses, "REPORT_MOUSE_POSITION", 0):
                action = "drag"
            else:
                continue
            yield action, x, y

    def scroll(self, direction):
        height, columns = self.screen.getmaxyx()
        body = max(1, height - 3)
        if direction in ("up", "down"):
            step = -3 if direction == "up" else 3
            self.top = min(max(0, self.top + step), self.scroll_limit(body))
        else:
            room = max(1, columns - 1 - self.gutter_width())
            longest = max((visual_column(line) for line in self.lines[self.top:self.top + body]), default=0)
            step = -8 if direction == "left" else 8
            self.left = min(max(0, self.left + step), max(0, longest - room + room // 2))
        self.browsing = True

    def scroll_limit(self, body):
        return max(0, len(self.lines) - body + body // 2)

    def mouse_event(self, action, x, y):
        if action in WHEEL:
            self.scroll(action)
            return
        height, columns = self.screen.getmaxyx()
        first_text_row = self.sticky_count + 1
        inside = columns >= 16 and first_text_row <= y <= height - 3
        start = action in ("press", "click")
        if start:
            self.mouse_down = action == "press" and inside
            if not inside:
                return
        elif not self.mouse_down:
            return
        if action == "release":
            self.mouse_down = False
        if columns < 16 or height < 5:
            return
        y = min(height - 3, max(first_text_row, y))
        self.row = min(self.top + y - first_text_row, len(self.lines) - 1)
        target = max(0, x - self.gutter_width() + self.left)
        self.col = 0
        column = 0
        for char in self.lines[self.row]:
            next_column = column + width(cells(char, column))
            if next_column > target:
                break
            self.col += 1
            column = next_column
        if start:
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

    def draw(self):
        screen = self.screen
        screen.erase()
        height, columns = screen.getmaxyx()
        span = columns - 1
        if height < 5 or span < 15:
            screen.addstr(0, 0, "Resize terminal"[:max(0, span)])
            screen.refresh()
            return
        body = height - 3
        gutter = self.gutter_width()
        room = span - gutter
        cursor = visual_column(self.lines[self.row][:self.col])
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
        self.bar(height - 2, f" {self.row + 1}:{self.col + 1}  {self.message}", span)
        if self.extended_keys and sys.platform == "darwin":
            hints = " ⌘O Open  ⌘S Save  ⌘B Build  ⌘R Run  ⌘F Find  ^N/^P Tabs  ⌘, Settings  ⌘N New"
        else:
            hints = " ^O Open  ^S Save  ^B Build  ^R Run  ^F Find  ^N/^P Tabs  F6 Settings  F4 New"
        screen.addstr(height - 1, 0, fit(hints, 0, span))
        y, x = self.row - self.top + self.sticky_count + 1, gutter + cursor - self.left
        visible = self.sticky_count + 1 <= y <= body and gutter <= x < span
        if visible != self.cursor_visible:
            try:
                curses.curs_set(int(visible))
            except curses.error:
                pass
            self.cursor_visible = visible
        if visible:
            self.draw_matches(y, x, body, span)
            screen.move(y, x)
        screen.refresh()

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
                    self.screen.addstr(y, gutter + max(0, column - self.left), rendered, attr)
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
            self.screen.addstr(y, gutter + max(0, column - self.left), visible, curses.A_REVERSE)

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
        try:
            if sys.platform == "darwin":
                subprocess.run(["/usr/bin/pbcopy"], input=value.encode("utf-8"), check=True, timeout=3)
            elif os.name == "nt":
                subprocess.run(["clip.exe"], input=value.encode("utf-16"), check=True, timeout=3)
            else:
                clipboard = base64.b64encode(value.encode("utf-8")).decode("ascii")
                print(f"\x1b]52;c;{clipboard}\x07", end="", flush=True)
        except (OSError, subprocess.SubprocessError) as error:
            self.message = f"Copy failed: {error}"
        else:
            label = "Selection" if selection else "Line"
            destination = "copied" if sys.platform == "darwin" or os.name == "nt" else "sent to terminal clipboard"
            self.message = f"{label} {destination}"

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
            clicked = next((y for action, _, y in events
                            if action in {"press", "click"} and 1 <= y <= min(count, len(names) - top)), None)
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
        source = text.replace("\r\n", "\n").replace("\r", "\n")
        source = "".join(char for char in source if char.isprintable() or char in "\t\n")
        if not source:
            return
        self.delete_selection()
        parts = source.split("\n")
        inserted_rows = len(parts) - 1
        column = len(parts[-1]) if inserted_rows else self.col + len(source)
        line = self.lines[self.row]
        parts[0] = line[:self.col] + parts[0]
        parts[-1] += line[self.col:]
        self.lines[self.row:self.row + 1] = parts
        self.invalidate_syntax(self.row)
        self.row += inserted_rows
        self.col = column
        self.dirty = True
        self.message = ""

    def code_context(self, line, column):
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
        if value in NAVIGATION_CODES:
            return self.decode_csi(f"1;{flags + 1}{NAVIGATION_CODES[value]}") if flags else CSI_KEYS[NAVIGATION_CODES[value]]
        if flags in (8, 32) and value <= 0x10FFFF:
            return COMMAND_KEYS.get(chr(value), ("ignored-key",))
        if flags == 4 and (value == 32 or ord("a") <= value <= ord("z")):
            return chr(value & 31)
        if flags in (0, 1) and 0 <= value <= 0x10FFFF:
            return chr(value)
        return ("ignored-key",)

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
                if (self.preferences["pairs"] and is_code and PAIRS.get(before[-1]) == after[:1]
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
                if (key in CLOSERS and not escaped_quote) or (key == ";" and before.endswith("}")):
                    self.col += 1
                    return
            closing = ""
            if (self.preferences["pairs"] and is_code and key in PAIRS and not escaped_quote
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
            pending = self.index_stale and self.path.suffix in CODE_FILES and (
                self.preferences["highlight"] or self.preferences["completion"] or refresh_completion
            )
            if pending or self.index_job:
                try:
                    key = self.read_key(30 if self.index_job else 120)
                except curses.error:
                    if pending and self.index_job is None:
                        self.begin_index()
                    redraw = False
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
                self.edit(key)
                if (self.preferences["completion"] and isinstance(key, str)
                        and (key.isalnum() or key in "_#<\"/")):
                    self.complete_identifier()
                    refresh_completion = True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?")
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--build", action="store_true", help="build without opening the editor")
    actions.add_argument("--run", action="store_true", help="build and run without opening the editor")
    options = parser.parse_args()
    try:
        if options.run:
            return run(options.file or Path("main.cpp"))
        if options.build:
            build(options.file or Path("main.cpp"))
        else:
            curses.wrapper(lambda screen: Editor(screen, options.file).loop())
        return 0
    except (BuildError, OSError, ValueError, curses.error) as error:
        parser.exit(1, f"devterm: {error}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
