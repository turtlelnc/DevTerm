#!/usr/bin/env python3
"""A small full-screen terminal editor for single-file C and C++ programs."""
import argparse
import curses
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unicodedata

from devterm_build import BuildError, CONFIG, build, default_config, project_file, run
from highlight import lex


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


def fit(text, left, size, column=0):
    """Clip a line by terminal cells, preserving tab stops."""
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
        self.settings_source = None
        self.open(path)
        self.styles = {}
        if curses.has_colors():
            curses.start_color()
            for number, (style, color) in enumerate({
                "keyword": curses.COLOR_CYAN, "string": curses.COLOR_GREEN,
                "comment": curses.COLOR_MAGENTA, "number": curses.COLOR_YELLOW,
                "directive": curses.COLOR_WHITE,
            }.items(), 1):
                curses.init_pair(number, color, curses.COLOR_BLACK)
                self.styles[style] = curses.color_pair(number)
        curses.raw()
        self.screen.keypad(True)

    def open(self, path):
        path = path.expanduser().absolute()
        lines, newline, encoding = read_source(path)
        self.path, self.lines, self.newline, self.encoding = path, lines, newline, encoding
        self.row = self.col = self.top = self.left = 0
        self.syntax = []
        self.dirty = False
        self.message = "Opened" if path.exists() else "New file"

    def save(self):
        target = self.path.resolve()
        temporary = None
        try:
            existing_mode = stat.S_IMODE(target.stat().st_mode) if target.exists() else None
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(self.newline.join(self.lines).encode(self.encoding))
            if existing_mode is not None:
                temporary.chmod(existing_mode)
            os.replace(temporary, target)
        except (OSError, UnicodeError) as error:
            self.message = f"Save failed: {error}"
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
        self.dirty = False
        self.message = "Saved"
        return True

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
        gutter = max(4, len(str(len(self.lines))) + 2)
        room = span - gutter
        cursor = 0
        for char in self.lines[self.row][:self.col]:
            cursor += width(cells(char, cursor))
        self.top = max(0, min(self.row, max(self.top, self.row - body + 1)))
        self.left = max(0, min(cursor, max(self.left, cursor - room + 1)))
        badge = " *" if self.dirty else ""
        self.bar(0, f" DevTerm  |  {self.path.name}{badge}", span)
        for y, line in enumerate(self.lines[self.top:self.top + body], 1):
            screen.addstr(y, 0, f"{self.top + y:>{gutter - 2}}  ", curses.A_DIM)
            self.paint_line(y, gutter, room, line, self.top + y - 1)
        self.bar(height - 2, f" {self.row + 1}:{self.col + 1}  {self.message}", span)
        screen.addstr(height - 1, 0, fit(" ^O Open  ^S Save  ^B Build  ^R Run  F6 Settings  ^Q Quit", 0, span))
        screen.move(self.row - self.top + 1, gutter + cursor - self.left)
        screen.refresh()

    def paint_line(self, y, gutter, room, line, index):
        while len(self.syntax) <= index:
            state = self.syntax[-1][1] if self.syntax else None
            self.syntax.append(lex(self.lines[len(self.syntax)], state))
        start = column = 0
        for left, right, style in [*self.syntax[index][0], (len(line), len(line), None)]:
            for segment, attr in ((line[start:left], 0), (line[left:right], self.styles.get(style, 0))):
                if column >= self.left + room:
                    return
                rendered = fit(segment, self.left, room, column)
                if rendered:
                    self.screen.addstr(y, gutter + max(0, column - self.left), rendered, attr)
                for char in segment:
                    column += width(cells(char, column))
            start = right

    def bar(self, row, text, span):
        visible = fit(text, 0, span)
        self.screen.addstr(row, 0, visible + " " * (span - width(visible)), curses.A_REVERSE)

    def prompt(self, label):
        value = ""
        while True:
            height, columns = self.screen.getmaxyx()
            span = columns - 1
            preview = label + value
            visible = fit(preview, max(0, width(preview) - span + 1), span)
            self.bar(height - 1, visible, span)
            self.screen.move(height - 1, min(width(visible), span))
            self.screen.refresh()
            key = self.screen.get_wch()
            if key in ("\n", "\r", curses.KEY_ENTER):
                return value
            if key in ("\x1b", "\x03"):
                return ""
            if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                value = value[:-1]
            elif isinstance(key, str) and key.isprintable():
                value += key

    def confirm_leave(self):
        if not self.dirty:
            return True
        choice = self.prompt("Unsaved changes. Save? [y/n/Esc] ").lower()
        return choice == "n" or (choice == "y" and self.save())

    def settings(self):
        if self.path.name == CONFIG:
            if self.settings_source is not None and self.confirm_leave():
                self.open(self.settings_source)
                self.settings_source = None
            return
        if self.dirty and not self.save():
            return
        source = self.path
        config = project_file(source)
        self.open(config)
        self.settings_source = source
        if not config.exists():
            self.lines = json.dumps(default_config(source), indent=2).split("\n") + [""]
            self.dirty = True
        self.message = "Project settings  |  F6 returns to source"

    def compile(self, execute):
        if self.dirty and not self.save():
            return

        curses.def_prog_mode()
        curses.endwin()
        try:
            if execute:
                self.message = f"Program exited ({run(self.path)})"
            else:
                build(self.path)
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

    def read_key(self):
        key = self.screen.get_wch()
        if key != "\x1b":
            return key
        self.screen.timeout(40)
        try:
            following = self.screen.get_wch()
        except curses.error:
            return key
        finally:
            self.screen.timeout(-1)
        bindings = {"b": "\x02", "r": "\x12", "s": "\x13", ",": curses.KEY_F6}
        return bindings.get(following, following)

    def edit(self, key):
        changed_row = self.row
        line = self.lines[self.row]
        before, after = line[:self.col], line[self.col:]
        if key in ("\n", "\r", curses.KEY_ENTER):
            indent = before[:len(before) - len(before.lstrip(" \t"))]
            self.lines[self.row:self.row + 1] = [before, indent + after]
            self.row += 1
            self.col = len(indent)
        elif key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
            if self.col:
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
            self.lines[self.row] = before + key + after
            self.col += len(key)
        else:
            return
        del self.syntax[min(changed_row, self.row):]
        self.dirty = True
        self.message = ""

    def move(self, key):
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
            self.col = 0
        elif key == curses.KEY_END:
            self.col = length
        else:
            page = max(1, self.screen.getmaxyx()[0] - 3)
            offset = {curses.KEY_UP: -1, curses.KEY_DOWN: 1,
                      curses.KEY_PPAGE: -page, curses.KEY_NPAGE: page}[key]
            self.row = min(len(self.lines) - 1, max(0, self.row + offset))
            self.col = min(self.col, len(self.lines[self.row]))

    def loop(self):
        motion = {curses.KEY_LEFT, curses.KEY_RIGHT, curses.KEY_UP, curses.KEY_DOWN,
                  curses.KEY_HOME, curses.KEY_END, curses.KEY_PPAGE, curses.KEY_NPAGE}
        while True:
            self.draw()
            key = self.read_key()
            if key == "\x11":
                if self.confirm_leave():
                    return
            elif key == "\x0f":
                name = self.prompt("Open file (Esc to cancel): ")
                if name and self.confirm_leave():
                    try:
                        self.open(Path(name))
                        self.settings_source = None
                    except (OSError, ValueError) as error:
                        self.message = f"Open failed: {error}"
            elif key == "\x13":
                self.save()
            elif key in (curses.KEY_F5, curses.KEY_F9, "\x02", "\x12"):
                self.compile(execute=key in (curses.KEY_F5, "\x12"))
            elif key == curses.KEY_F6:
                try:
                    self.settings()
                except (OSError, ValueError) as error:
                    self.message = f"Settings: {error}"
            elif key in motion:
                self.move(key)
            else:
                self.edit(key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?", default=Path("main.cpp"))
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument("--build", action="store_true", help="build without opening the editor")
    actions.add_argument("--run", action="store_true", help="build and run without opening the editor")
    options = parser.parse_args()
    try:
        if options.run:
            return run(options.file)
        if options.build:
            build(options.file)
        else:
            curses.wrapper(lambda screen: Editor(screen, options.file).loop())
        return 0
    except (BuildError, OSError, ValueError, curses.error) as error:
        parser.exit(1, f"devterm: {error}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
