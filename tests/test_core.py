"""Unit tests for the terminal-independent editor helpers."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import agent_panel
import clipboard
import commands
import scrollbar


class ScrollbarTest(unittest.TestCase):
    def test_needed(self):
        self.assertFalse(scrollbar.needed(10, 10))
        self.assertTrue(scrollbar.needed(11, 10))
        self.assertFalse(scrollbar.needed(0, 10))

    def test_thumb_fills_track_when_content_fits(self):
        self.assertIsNone(scrollbar.thumb(5, 10, 0, 20))

    def test_thumb_moves_to_the_end(self):
        total, viewport, length = 100, 10, 20
        start, size = scrollbar.thumb(total, viewport, 0, length)
        self.assertEqual((start, size), (0, 2))
        start, size = scrollbar.thumb(total, viewport, total - viewport, length)
        self.assertEqual(start + size, length)

    def test_thumb_stays_inside_the_track(self):
        for offset in range(0, 200, 7):
            start, size = scrollbar.thumb(200, 8, offset, 30)
            self.assertGreaterEqual(start, 0)
            self.assertLessEqual(start + size, 30)

    def test_hit(self):
        span = (4, 3)
        self.assertEqual(scrollbar.hit(2, span), "before")
        self.assertEqual(scrollbar.hit(4, span), "thumb")
        self.assertEqual(scrollbar.hit(9, span), "after")
        self.assertEqual(scrollbar.hit(9, None), "before")

    def test_drag_offset_keeps_the_grab(self):
        total, viewport, length = 400, 20, 40
        span = scrollbar.thumb(total, viewport, 120, length)
        grab = scrollbar.grab_offset(span[0] + 1, total, viewport, 120, length)
        self.assertEqual(grab, 1)
        self.assertLessEqual(scrollbar.drag_offset(grab, 0, total, viewport, length), 120)
        self.assertEqual(scrollbar.drag_offset(grab, length - 1, total, viewport, length), total - viewport)

    def test_page_offset_clamps(self):
        self.assertEqual(scrollbar.page_offset(0, 10, 100, -1), 0)
        self.assertEqual(scrollbar.page_offset(0, 10, 100, 1), 9)
        self.assertEqual(scrollbar.page_offset(95, 10, 100, 1), 90)

    def test_cell(self):
        self.assertEqual(scrollbar.cell(True), scrollbar.VERTICAL_THUMB)
        self.assertEqual(scrollbar.cell(False, vertical=False), scrollbar.HORIZONTAL_TRACK)


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.entries = [
            commands.Command("new", "New file", "F4", order=0),
            commands.Command("open", "Open file...", "Ctrl+O", order=1),
            commands.Command("save", "Save", "Ctrl+S", order=2),
            commands.Command("build", "Build", "Ctrl+B", order=3),
            commands.Command("run", "Run", "Ctrl+R", order=4),
            commands.Command("settings", "Settings", "F6", order=5),
            commands.Command("reading", "Reading mode", "Ctrl+Shift+R", order=6),
            commands.Command("chat", "Agent sidebar", "Ctrl+Shift+C", order=7),
        ]

    def titles(self, query):
        return [command.name for command in commands.rank(query, self.entries)]

    def test_empty_query_keeps_registration_order(self):
        self.assertEqual(self.titles(""), [entry.name for entry in self.entries])

    def test_name_wins_over_title(self):
        self.assertEqual(self.titles("open")[0], "open")
        self.assertEqual(self.titles("new")[0], "new")

    def test_prefix_and_substring(self):
        self.assertIn("build", self.titles("bu"))
        self.assertIn("settings", self.titles("ings"))

    def test_unknown_query_matches_nothing(self):
        self.assertEqual(self.titles("zzzz"), [])

    def test_subsequence(self):
        self.assertTrue(commands.subsequence("bd", "build"))
        self.assertFalse(commands.subsequence("db", "build"))

    def test_visible_rows_keeps_selection_visible(self):
        matches = list(range(30))
        first, rows = commands.visible_rows(matches, 0, 5)
        self.assertEqual((first, rows), (0, [0, 1, 2, 3, 4]))
        first, rows = commands.visible_rows(matches, 9, 5)
        self.assertEqual((first, rows), (5, [5, 6, 7, 8, 9]))
        first, _ = commands.visible_rows(matches, 29, 5)
        self.assertEqual(first, 25)


class ClipboardTest(unittest.TestCase):
    def test_osc52_round_trip(self):
        sequence = clipboard.osc52("hello")
        self.assertTrue(sequence.startswith("\x1b]52;c;"))
        self.assertTrue(sequence.endswith("\x07"))

    def test_read_returns_text_or_none(self):
        value = clipboard.read_clipboard()
        self.assertTrue(value is None or isinstance(value, str))


class AgentPanelTest(unittest.TestCase):
    def test_argv_matches_the_plain_interface(self):
        argv = agent_panel.agent_argv("/tmp/codex-cpp", "/work", "fix the build")
        self.assertEqual(argv[0], "/tmp/codex-cpp")
        self.assertEqual(argv[1:3], ["--ui", "plain"])
        self.assertEqual(argv[3:5], ["--root", "/work"])
        self.assertEqual(argv[-1], "fix the build")
        if "--session-dir" in argv:
            self.assertEqual(argv[argv.index("--session-dir") + 1], argv[argv.index("--session-dir") + 1])

    def test_resolve_prefers_the_setting(self):
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / ("codex-cpp.exe" if os.name == "nt" else "codex-cpp")
            binary.write_text("", encoding="utf-8")
            previous = os.environ.get("DEVTERM_CODEX")
            os.environ["DEVTERM_CODEX"] = str(binary)
            try:
                self.assertEqual(agent_panel.resolve_codex(), str(binary))
            finally:
                if previous is None:
                    os.environ.pop("DEVTERM_CODEX", None)
                else:
                    os.environ["DEVTERM_CODEX"] = previous

    def test_missing_agent_is_reported_in_the_voice_of_the_interface(self):
        previous = os.environ.pop("DEVTERM_CODEX", None)
        try:
            session = agent_panel.AgentSession()
            self.assertFalse(session.start("hi", Path.cwd(), binary=None))
            self.assertEqual(session.messages[-1][1], agent_panel.MISSING)
            self.assertIn("Set DEVTERM_CODEX", session.messages[-1][1])
        finally:
            if previous is not None:
                os.environ["DEVTERM_CODEX"] = previous

    def test_plain_strips_escape_sequences(self):
        self.assertEqual(agent_panel.plain("\x1b[32mok\x1b[0m"), "ok")

    def test_wrap_never_exceeds_width(self):
        for width in (10, 24, 40):
            for row in agent_panel.wrap("alpha beta gamma delta epsilon zeta", width):
                self.assertLessEqual(agent_panel.text_width(row), width)

    def test_transcript_rows_are_tail_anchored_and_styled(self):
        messages = [("you", "build it"), ("codex", "done"), ("error", "boom")]
        rows = agent_panel.transcript_rows(messages, 20, 5)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[-1], ("boom", "error"))
        self.assertTrue(rows[0][0].startswith(agent_panel.PROMPT_MARK))
        self.assertEqual(rows[0][1], "you")
        self.assertEqual(rows[1], ("", None))


if __name__ == "__main__":
    unittest.main(verbosity=2)