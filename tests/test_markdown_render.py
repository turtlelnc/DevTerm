"""Unit tests for the Markdown renderer: the reading mode preview depends on them."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import markdown_render


def text_of(row):
    return "".join(text for text, _ in row)


def styles_of(row):
    return [style for _, style in row if style]


class RenderTest(unittest.TestCase):
    def render(self, source, width=40):
        return markdown_render.render_markdown(source, width)

    def rows(self, source, width=40):
        return [text_of(row) for row in self.render(source, width)]

    def assertFits(self, source, width):
        for row in self.render(source, width):
            self.assertLessEqual(markdown_render.visible_len(row), width,
                                 f"row {text_of(row)!r} is wider than {width}")

    def test_empty_input_is_one_blank_row(self):
        self.assertEqual(self.rows(""), [""])
        self.assertEqual(self.render("   \n\n"), [[("", None)]])

    def test_paragraph_reflows_without_breaking_words(self):
        source = "alpha beta gamma delta epsilon zeta eta theta"
        rows = self.rows(source, 20)
        self.assertGreater(len(rows), 1)
        self.assertFits(source, 20)
        self.assertEqual(" ".join(rows).split(), source.split())
        for row in rows:
            self.assertLessEqual(len(row), 20)

    def test_heading_levels_and_styles(self):
        rows = self.render("# One\n## Two\n### Three\n#### Four", 40)
        self.assertEqual(text_of(rows[0]), "One")
        self.assertEqual(styles_of(rows[0]), ["h1"])
        self.assertEqual(styles_of(rows[1]), ["rule"])
        self.assertEqual(markdown_render.visible_len(rows[1]), 40)
        self.assertEqual(styles_of(rows[2]), ["h2"])
        self.assertEqual(styles_of(rows[3]), ["h3"])
        self.assertEqual(styles_of(rows[4]), ["h3"])
        self.assertNotIn("#", "".join(text_of(row) for row in rows))

    def test_inline_styles_keep_their_punctuation(self):
        rows = self.rows("A **bold**, *italic*, `code` and a [link](https://example.test).", 48)
        joined = " ".join(rows)
        self.assertIn("bold, italic, code and a link (https://example.test).", joined)
        styles = [style for row in self.render("**b** *i* `c` [t](u)", 40) for style in styles_of(row)]
        self.assertEqual(styles, ["bold", "italic", "code", "link"])

    def test_code_span_and_link_without_spaces_between_words(self):
        rows = self.rows("see `a b` then [x](y) z", 40)
        self.assertEqual(rows, ["see a b then x (y) z"])

    def test_fenced_block_keeps_its_lines(self):
        source = "```cpp\nint main() {\n    return 0;\n}\n```\n"
        rows = self.render(source, 40)
        self.assertEqual(styles_of(rows[0]), ["fence-lang"])
        self.assertIn("cpp", text_of(rows[0]))
        self.assertEqual([text_of(row).strip() for row in rows[1:]],
                         ["int main() {", "return 0;", "}"])
        self.assertFits("\n".join(["x" * 200]), 30)

    def test_unterminated_fence_keeps_the_body(self):
        rows = self.rows("```\nfirst\nsecond\n", 40)
        self.assertEqual([row.strip() for row in rows], ["first", "second"])

    def test_bullets_indent_and_hang(self):
        rows = self.render("- one\n- two\n  - nested\n- a much longer item that must wrap", 24)
        texts = [text_of(row) for row in rows]
        self.assertEqual(texts[0], "• one")
        self.assertEqual(texts[2], "  • nested")
        self.assertEqual(styles_of(rows[0]), ["bullet"])
        self.assertTrue(any(text.startswith("  ") and not text.startswith("  •")
                            for text in texts), texts)

    def test_ordered_list_keeps_the_marker(self):
        rows = self.rows("1. first\n2) second", 40)
        self.assertEqual(rows, ["1. first", "2) second"])

    def test_blockquote_marks_every_row(self):
        source = "> quoted text that needs to wrap around the line"
        rows = self.rows(source, 24)
        self.assertTrue(all(row.startswith("│ ") for row in rows), rows)
        self.assertFits(source, 24)

    def test_thematic_break(self):
        rows = self.render("---", 20)
        self.assertEqual(text_of(rows[0]), "─" * 20)
        self.assertEqual(styles_of(rows[0]), ["rule"])

    def test_table_hides_the_delimiter_and_aligns(self):
        rows = self.render("| a | b |\n| --- | --- |\n| 1 | 22 |", 40)
        self.assertEqual(len(rows), 2)
        self.assertEqual(styles_of(rows[0])[:1], ["bold"])
        self.assertEqual(text_of(rows[0]), "a │ b ")
        self.assertEqual(text_of(rows[1]), "1 │ 22")
        self.assertIn("table", styles_of(rows[1]))

    def test_reference_links_resolve_and_definitions_disappear(self):
        rows = self.rows("[label]: https://example.test/x\nSee [the label][label].", 60)
        self.assertEqual(rows, ["See the label (https://example.test/x)."])

    def test_escapes_stay_literal(self):
        self.assertEqual(self.rows("\\*plain\\* and \\|pipe", 40), ["*plain* and |pipe"])

    def test_tabs_and_crlf_are_accepted(self):
        rows = self.rows("a\tb\r\nsecond line", 40)
        self.assertEqual(rows, ["a b second line"])
        self.assertEqual([row.strip() for row in self.rows("\tcode line", 40)], ["code line"])

    def test_narrow_width_is_clamped(self):
        for row in self.render("a very long paragraph of words", 5):
            self.assertLessEqual(markdown_render.visible_len(row), 20)

    def test_long_word_is_split_across_rows(self):
        rows = self.rows("x" * 45, 20)
        self.assertEqual(len(rows), 3)
        self.assertEqual("".join(rows), "x" * 45)

    def test_autolink_keeps_its_brackets(self):
        rows = self.render("<https://auto.test/x>", 60)
        self.assertEqual(text_of(rows[0]), "<https://auto.test/x>")
        self.assertEqual(styles_of(rows[0]), ["link"])

    def test_plain_markdown_matches_render_markdown(self):
        source = "# T\n\n- a\n"
        self.assertEqual(markdown_render.plain_markdown(source, 30),
                         [text_of(row) for row in markdown_render.render_markdown(source, 30)])

    def test_none_and_non_string_input_are_tolerated(self):
        self.assertEqual(self.rows(None), [""])
        self.assertEqual(self.rows(12345, 30), ["12345"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
