"""Unit tests for the reading mode model."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import reading_model


class PreviewModeTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def file(self, name, data):
        path = self.root / name
        path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def test_markdown_family(self):
        for name in ("notes.md", "guide.markdown", "page.mdx"):
            self.assertEqual(reading_model.preview_mode(self.file(name, "# t\n")), "markdown")

    def test_images(self):
        self.assertEqual(reading_model.preview_mode(self.file("shot.png", b"\x89PNG\r\n")), "image")

    def test_code_and_text(self):
        self.assertEqual(reading_model.preview_mode(self.file("main.cpp", "int main(){}\n")), "code")
        self.assertEqual(reading_model.preview_mode(self.file("notes.txt", "hello\n")), "text")

    def test_binary_and_empty(self):
        self.assertEqual(reading_model.preview_mode(self.file("blob.bin", b"\x00\x01\x02")), "binary")
        self.assertEqual(reading_model.preview_mode(self.file("zero.txt", b"")), "empty")
        self.assertEqual(reading_model.preview_mode(self.root / "missing.txt"), "empty")

    def test_read_preview_normalises_newlines_and_bom(self):
        path = self.file("bom.txt", "\ufeffa\r\nb\r\n")
        text, truncated, mode = reading_model.read_preview(path)
        self.assertEqual(text, "a\nb\n")
        self.assertFalse(truncated)
        self.assertEqual(mode, "text")

    def test_read_preview_truncates(self):
        path = self.file("long.txt", "x" * 500)
        text, truncated, mode = reading_model.read_preview(path, max_bytes=100)
        self.assertEqual(len(text), 100)
        self.assertTrue(truncated)

    def test_read_preview_skips_binary_body(self):
        text, truncated, mode = reading_model.read_preview(self.file("blob.bin", b"\x00a"))
        self.assertEqual((text, truncated, mode), ("", False, "binary"))


class TreeTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "main.cpp").write_text("int main(){}\n", encoding="utf-8")
        (self.root / "docs").mkdir()
        (self.root / "readme.md").write_text("# hi\n", encoding="utf-8")
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("", encoding="utf-8")
        (self.root / "node_modules").mkdir()

    def names(self, expanded):
        return [entry.name for entry in reading_model.list_entries(self.root, expanded)]

    def test_directories_come_first_and_are_collapsed(self):
        entries = reading_model.list_entries(self.root, set())
        self.assertEqual([entry.name for entry in entries], ["docs", "src", "readme.md"])
        self.assertTrue(all(entry.depth == 0 for entry in entries))

    def test_expanded_folder_reveals_children(self):
        entries = reading_model.list_entries(self.root, {self.root / "src"})
        names = [entry.name for entry in entries]
        self.assertIn("main.cpp", names)
        child = next(entry for entry in entries if entry.name == "main.cpp")
        self.assertEqual(child.depth, 1)
        self.assertFalse(child.is_dir)

    def test_skips_repository_noise(self):
        self.assertNotIn(".git", self.names(set()))
        self.assertNotIn("node_modules", self.names(set()))

    def test_missing_root_is_empty(self):
        self.assertEqual(reading_model.list_entries(self.root / "gone", set()), [])


class RowsTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)

    def test_wrap_lines_numbering_and_clipping(self):
        rows = reading_model.wrap_lines(["abcdef", "gh"], 8, numbered=True)
        self.assertEqual(rows, ["1  abcde", "2  gh"])
        self.assertEqual(len(reading_model.wrap_lines(["abcdef"], 8, numbered=False)[0]), 6)
        self.assertEqual(reading_model.clip("abcdef", 3), "abc")

    def test_preview_rows_for_each_mode(self):
        notes = self.root / "notes.md"
        notes.write_text("# Title\n\n- item\n", encoding="utf-8")
        rows, mode, truncated = reading_model.preview_rows(notes, 40)
        self.assertEqual(mode, "markdown")
        self.assertEqual("".join(span[0] for span in rows[0]).strip(), "Title")
        code = self.root / "main.c"
        code.write_text("int main(void) {}\n", encoding="utf-8")
        rows, mode, _ = reading_model.preview_rows(code, 40)
        self.assertEqual(mode, "code")
        self.assertIn("int main", rows[0])
        binary = self.root / "blob.bin"
        binary.write_bytes(b"\x00\x01")
        self.assertEqual(reading_model.preview_rows(binary, 40), ([reading_model.BINARY_MESSAGE], "binary", False))
        empty = self.root / "zero.txt"
        empty.write_bytes(b"")
        self.assertEqual(reading_model.preview_rows(empty, 40), ([reading_model.EMPTY_MESSAGE], "empty", False))
        self.assertEqual(reading_model.preview_rows(None, 40)[1], "empty")


if __name__ == "__main__":
    unittest.main(verbosity=2)
