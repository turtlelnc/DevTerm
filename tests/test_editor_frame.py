"""Frame tests: drive the editor against a fake screen with no terminal attached."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent / "stubs"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import curses  # the stand-in in tests/stubs, on purpose
import devterm


class Screen:
    """A cell grid that fails loudly when the editor writes outside the window."""

    def __init__(self, height=30, columns=100):
        self.height = height
        self.columns = columns
        self.cells = [[" "] * columns for _ in range(height)]
        self.attrs = [[0] * columns for _ in range(height)]
        self.cursor = (0, 0)
        self.timeout_ms = -1
        self.queue = []

    def erase(self):
        for row in range(self.height):
            self.cells[row] = [" "] * self.columns
            self.attrs[row] = [0] * self.columns

    def getmaxyx(self):
        return self.height, self.columns

    def addstr(self, y, x, text, attr=0):
        if not text:
            return
        if not 0 <= y < self.height:
            raise curses.error(f"row {y} is outside the window")
        if x < 0 or x + len(text) > self.columns:
            raise curses.error(f"{len(text)} cells at column {x} leave a {self.columns} column window")
        for offset, character in enumerate(text):
            self.cells[y][x + offset] = character
            self.attrs[y][x + offset] = attr

    def text(self, row):
        return "".join(self.cells[row])

    def attr(self, row, column):
        return self.attrs[row][column]

    def move(self, y, x):
        self.cursor = (y, x)

    def refresh(self):
        pass

    def clearok(self, flag):
        pass

    def keypad(self, flag):
        pass

    def timeout(self, value):
        self.timeout_ms = value

    def feed(self, keys):
        self.queue.extend(keys)

    def get_wch(self):
        if curses.pushback:
            return curses.pushback.pop(0)
        if self.queue:
            return self.queue.pop(0)
        raise curses.error("no input is queued")


def source_file(folder, name, text):
    path = Path(folder) / name
    path.write_text(text, encoding="utf-8")
    return path


class FrameTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        curses.pushback.clear()
        self.screen = Screen()

    def editor(self, name="main.cpp", text="#include <cstdio>\nint main() {\n    return 0;\n}\n"):
        return devterm.Editor(self.screen, source_file(self.folder.name, name, text))

    def joined(self):
        return "\n".join(self.screen.text(row) for row in range(self.screen.height))

    def test_frame_has_tabs_status_and_both_rails(self):
        editor = self.editor()
        editor.draw()
        self.assertIn("[main.cpp]", self.screen.text(0))
        self.assertIn("1:1", self.screen.text(self.screen.height - 2))
        self.assertIn(self.screen.text(self.screen.height - 3)[editor.gutter_width()], "─█")
        self.assertIn(self.screen.text(1)[self.screen.columns - 1], "│█")
        self.assertIn("Commands", self.screen.text(self.screen.height - 1))

    def test_long_files_show_one_thumb(self):
        editor = self.editor("big.c", "\n".join(f"int v{number};" for number in range(400)))
        editor.draw()
        rail = [self.screen.text(row)[self.screen.columns - 1]
                for row in range(1, editor.body_rows(self.screen.height) + 1)]
        self.assertGreaterEqual(rail.count("█"), 1)
        self.assertIn("│", rail)
        self.assertLess(rail.index("█"), len(rail) // 2)

    def test_dragging_the_vertical_rail_scrolls(self):
        editor = self.editor("big.c", "\n".join(f"int v{number};" for number in range(400)))
        editor.draw()
        rail = self.screen.columns - 1
        before = editor.top
        editor.mouse_event("press", rail, 1)
        editor.mouse_event("drag", rail, 20)
        editor.mouse_event("release", rail, 20)
        self.assertGreater(editor.top, before)

    def test_clicking_the_horizontal_rail_scrolls_right(self):
        editor = self.editor("wide.c", "x" * 600)
        editor.draw()
        row = self.screen.height - 3
        gutter = editor.gutter_width()
        self.assertEqual(editor.left, 0)
        editor.mouse_event("press", gutter + 60, row)
        self.assertGreater(editor.left, 0)

    def test_dragging_paints_a_live_selection(self):
        editor = self.editor()
        editor.draw()
        gutter = editor.gutter_width()
        editor.mouse_event("press", gutter + 2, 1)
        editor.mouse_event("drag", gutter + 9, 2)
        self.assertIsNotNone(editor.selection())
        editor.draw()
        painted = any(self.screen.attr(row, column) & curses.A_REVERSE
                      for row in (1, 2) for column in range(gutter, gutter + 12))
        self.assertTrue(painted)
        editor.mouse_event("release", gutter + 9, 2)
        self.assertIsNotNone(editor.selection())

    def test_double_click_selects_a_word(self):
        editor = self.editor("word.c", "int counter = 0;\n")
        editor.draw()
        editor.mouse_event("press", editor.gutter_width() + 5, 1)
        editor.mouse_event("double", editor.gutter_width() + 5, 1)
        self.assertEqual(editor.selection(), [(0, 4), (0, 11)])

    def test_paste_inserts_one_block(self):
        editor = self.editor()
        editor.anchor = None
        editor.row = editor.col = 0
        self.assertTrue(editor.insert_text("one\ntwo\nthree"))
        self.assertEqual(editor.lines[0], "one")
        self.assertEqual(editor.row, 2)
        self.assertEqual(editor.col, len("three"))
        self.assertTrue(editor.dirty)
        self.assertEqual(len(editor.lines), 7)

    def test_palette_runs_a_command(self):
        editor = self.editor()
        editor.open_palette()
        for character in "select all":
            editor.palette_key(character)
        self.assertEqual(editor.palette["matches"][0].name, "select all")
        editor.palette_key("\n")
        self.assertIsNone(editor.palette)
        self.assertEqual(editor.anchor, (0, 0))
        self.assertEqual(editor.col, len(editor.lines[-1]))

    def test_palette_draws_matches_and_keybindings(self):
        editor = self.editor()
        editor.draw()
        editor.open_palette()
        for character in "build":
            editor.palette_key(character)
        editor.draw()
        frame = self.joined()
        self.assertIn("Build", frame)
        self.assertIn("^B", frame)

    def test_reading_mode_previews_markdown(self):
        notes = source_file(self.folder.name, "notes.md",
                            "# Reading title\n\n- first item\n- second item\n\nA [link](https://example.test).\n")
        editor = self.editor("main.cpp")
        editor.enter_reading()
        editor.reading_open(notes)
        editor.draw()
        frame = self.joined()
        self.assertEqual(editor.mode, "reading")
        self.assertIn("notes.md", frame)
        self.assertIn("Reading title", frame)
        self.assertNotIn("# Reading title", frame)
        self.assertIn("first item", frame)

    def test_reading_mode_opens_any_file(self):
        target = source_file(self.folder.name, "other.txt", "plain text body\n")
        editor = self.editor()
        editor.enter_reading()
        editor.reading_open(target)
        editor.draw()
        self.assertIn("plain text body", self.joined())

    def test_agent_sidebar_reports_a_missing_binary(self):
        if devterm.resolve_codex() is not None:
            self.skipTest("codex-cpp is available on this machine")
        editor = self.editor()
        editor.focus_sidebar()
        editor.sidebar_input = "make it faster"
        editor.sidebar_key("\n")
        editor.draw()
        self.assertIn("Agent", self.screen.text(0))
        self.assertEqual(editor.agent.messages[-1][1], devterm.MISSING)
        self.assertIn("codex-cpp was not found", editor.agent.messages[-1][1])

    def test_sidebar_timeout_keeps_polling_and_preserves_draft(self):
        from unittest.mock import Mock
        editor = self.editor()
        editor.focus_sidebar()
        editor.agent.working = True
        editor.sidebar_input = "中文"
        editor.sidebar_key("\r")
        self.assertEqual(editor.sidebar_input, "中文")
        editor.draw()
        self.assertEqual(self.screen.cursor, (self.screen.height - 2, editor.panes(self.screen.columns)[1] + 6))
        editor.read_key = Mock(side_effect=[curses.error("no input"), "\x1b", "\x11"])
        editor.read_commands()
        self.assertEqual(editor.read_key.call_count, 3)

    def test_header_pair_and_chinese_comment(self):
        editor = self.editor(text="")
        for char in "#include <":
            editor.edit(char)
        self.assertEqual(editor.lines, ["#include <>"])
        editor.edit("\b")
        self.assertEqual(editor.lines, ["#include "])
        source = "#include <bits/stdc++.h> //中文注释("
        for char in source[len("#include "):]:
            editor.edit(char)
        self.assertEqual(editor.lines, [source])
        editor.draw()
        self.assertEqual(self.screen.cursor, (1, editor.gutter_width() + len(source) + 4))
        if sys.platform == "win32":
            self.assertIn("中 文 注 释 (", self.screen.text(1))
        editor.edit("\n")
        for char in "cout << a < b":
            editor.edit(char)
        self.assertEqual(editor.lines[1], "cout << a < b")

    def test_sidebar_and_editor_share_the_frame(self):
        editor = self.editor()
        editor.focus_sidebar()
        editor.draw()
        editor_columns, sidebar_left, sidebar_size = editor.panes(self.screen.columns)
        self.assertGreater(sidebar_size, 0)
        self.assertIn("Agent", self.screen.text(0)[sidebar_left:])
        self.assertIn("[main.cpp]", self.screen.text(0)[:editor_columns])

    def test_ctrl_shift_chords_reach_the_new_surfaces(self):
        editor = self.editor()
        self.assertEqual(editor.decode_csi("112;6u"), ("palette",))
        self.assertEqual(editor.decode_csi("99;6u"), ("sidebar",))
        self.assertEqual(editor.decode_csi("27;6;99~"), ("sidebar",))
        self.assertEqual(editor.decode_csi("27;6;112~"), ("palette",))
        self.assertEqual(editor.decode_csi("113;5u"), "\x11")
        self.assertEqual(editor.decode_csi("99;5u"), "\x03")
        self.assertEqual(editor.decode_csi("27;5;113~"), "\x1b")
        self.assertEqual(editor.decode_csi("57350;10u"), curses.KEY_SHOME)
        self.assertEqual(editor.decode_csi("57350;2u"), curses.KEY_SLEFT)
        self.assertEqual(editor.decode_csi("112;2u"), "p")
        self.assertEqual(editor.decode_csi("A"), curses.KEY_UP)

    def test_chord_table_covers_the_documented_commands(self):
        editor = self.editor()
        for letter, action in (("p", "palette"), ("c", "sidebar"), ("a", "agent"),
                               ("s", "save"), ("o", "open"), ("b", "build"),
                               ("r", "run"), ("f", "find"), ("n", "new"),
                               ("v", "clipboard")):
            self.assertEqual(editor.chord(ord(letter), 5), (action,))

    def test_a_burst_stops_at_tab_and_puts_it_back(self):
        editor = self.editor("burst.cpp", "")
        self.screen.feed(["b", "\t", "c"])
        self.assertEqual(editor.read_burst("a"), "ab")
        self.assertEqual(curses.pushback, ["\t"])
        self.assertEqual(self.screen.queue, ["c"])

    def test_typing_a_burst_still_pairs_brackets(self):
        editor = self.editor("pairs.cpp", "")
        editor.preferences = {**editor.preferences, "completion": False}
        self.screen.feed(list("a(") + ["\x11", "n", "\r"])
        editor.read_commands()
        self.assertEqual(editor.lines[0], "a()")
        self.assertEqual(editor.col, 2)

    def test_a_long_burst_still_pairs_a_declaration(self):
        editor = self.editor("decl.cpp", "")
        editor.preferences = {**editor.preferences, "completion": False}
        self.screen.feed(list("struct Widget {") + ["\x11", "n", "\r"])
        editor.read_commands()
        self.assertEqual(editor.lines, ["struct Widget {};"])

    def test_a_huge_paste_is_one_block(self):
        editor = self.editor("bulk.cpp", "")
        text = "x" * (5 * 1024)
        self.screen.feed(list(text) + ["\x11", "n", "\r"])
        editor.read_commands()
        self.assertEqual(len(editor.lines[0]), len(text))

    def test_typing_a_burst_still_smart_indents(self):
        editor = self.editor("block.cpp", "")
        editor.preferences = {**editor.preferences, "completion": False}
        self.screen.feed(list("if(x){") + ["\r"] + list("ab;") + ["\x11", "n", "\r"])
        editor.read_commands()
        self.assertEqual(editor.lines, ["if(x){", "    ab;", "}"])

    def test_typing_smoke_sequence_matches_the_packaged_test(self):
        # The packaged Linux test types this exact run and compares the file.
        path = Path(self.folder.name) / "pairs.cpp"
        editor = devterm.Editor(self.screen, path)
        self.screen.feed(list("if(x){") + ["\r"] + list("wchar_") + ["\t"]
                         + list(" value;") + ["\x13", "\x11"])
        editor.read_commands()
        self.assertEqual(path.read_text(encoding="utf-8"), "if(x){\n    wchar_t value;\n}")

    def test_settings_screen_accepts_mouse_presses(self):
        import os
        previous = os.environ.get("XDG_CONFIG_HOME")
        os.environ["XDG_CONFIG_HOME"] = self.folder.name
        try:
            editor = self.editor("settings.cpp", "")
            curses.mouse_queue.append((0, 5, 4, 0, curses.BUTTON1_PRESSED))
            self.screen.feed([curses.KEY_MOUSE, "\x1b"])
            editor.settings()
            self.assertFalse(editor.preferences["completion"])
            self.assertTrue((Path(self.folder.name) / "devterm" / "editor.json").exists())
        finally:
            curses.mouse_queue.clear()
            if previous is None:
                os.environ.pop("XDG_CONFIG_HOME", None)
            else:
                os.environ["XDG_CONFIG_HOME"] = previous

    def test_tiny_windows_do_not_crash(self):
        for height, columns in ((5, 16), (6, 24), (8, 30)):
            screen = Screen(height=height, columns=columns)
            editor = devterm.Editor(screen, source_file(self.folder.name, "tiny.c", "int x;\n"))
            editor.draw()
            editor.open_palette()
            editor.draw()


if __name__ == "__main__":
    unittest.main(verbosity=2)
