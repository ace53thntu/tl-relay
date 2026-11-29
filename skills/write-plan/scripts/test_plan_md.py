from __future__ import annotations

import pathlib
import unittest

from plan_md import Block, parse_blocks, prose_hash, render_inline, split_frontmatter

FIXTURE = (pathlib.Path(__file__).parent / "fixtures" / "plan.md").read_text()


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.meta, body, first = split_frontmatter(FIXTURE)
        self.blocks = parse_blocks(body, first)

    def test_frontmatter_reads_scalars_and_lists(self):
        self.assertEqual(self.meta["type"], "Implementation Plan")
        self.assertEqual(self.meta["affects"], ["demo-repo"])

    def test_task_heading_inside_a_fence_stays_code(self):
        headings = [b.text for b in self.blocks if b.kind == "heading" and b.level == 3]
        self.assertEqual(headings, ["Task 1: Parse the input", "Task 2: Render the page"])
        self.assertTrue(any("### Task 9: not a task" in b.text for b in self.blocks if b.kind == "code"))

    def test_code_body_is_kept_byte_for_byte(self):
        code = next(b for b in self.blocks if b.kind == "code" and b.lang == "python")
        self.assertIn(code.text, FIXTURE)

    def test_table_drops_the_separator_row(self):
        table = next(b for b in self.blocks if b.kind == "table")
        self.assertTrue(all(not set("".join(r)) <= set("-: |") for r in table.rows))

    def test_files_list_without_a_blank_line_is_a_list(self):
        files = next(b for b in self.blocks if b.kind == "list" and b.items[0].startswith("Create:"))
        self.assertEqual(len(files.items), 2)

    def test_rule_is_its_own_block(self):
        self.assertTrue(any(b.kind == "rule" for b in self.blocks))

    def test_unterminated_fence_names_its_line(self):
        with self.assertRaisesRegex(ValueError, "line 3 never closes"):
            parse_blocks("text\n\n```bash\nls\n")

    def test_unterminated_fence_after_frontmatter_names_the_file_line(self):
        _, body, first = split_frontmatter("---\ntype: X\n---\n\n```bash\nls\n")
        with self.assertRaisesRegex(ValueError, "line 5 never closes"):
            parse_blocks(body, first)


class InlineTest(unittest.TestCase):
    def test_escapes_then_renders(self):
        self.assertEqual(render_inline("a <b> **c** `<d>` [e](f)"),
                         'a &lt;b&gt; <strong>c</strong> <code>&lt;d&gt;</code> <a href="f">e</a>')

    def test_bold_inside_code_stays_literal(self):
        self.assertEqual(render_inline("`**x**`"), "<code>**x**</code>")

    def test_prose_hash_is_12_hex_of_stripped_sha256(self):
        self.assertEqual(prose_hash("  Hello  "), prose_hash("Hello"))
        self.assertRegex(prose_hash("Hello"), r"^[0-9a-f]{12}$")


if __name__ == "__main__":
    unittest.main()
