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

    def test_list_item_keeps_blank_lines_of_its_continuation(self):
        text = "- item\n\n  ```py\n  a\n\n  b\n  ```\n- next"
        block = parse_blocks(text)[0]
        self.assertEqual(block.items, ("item\n\n  ```py\n  a\n\n  b\n  ```", "next"))

    def test_table_cells_ignore_pipes_in_code_and_escaped_pipes(self):
        text = "| `a \\| b` | c |\n|---|---|\n| x \\| y | z |\n| `p|q` | r |"
        table = parse_blocks(text)[0]
        self.assertEqual(table.rows, (("`a | b`", "c"), ("x | y", "z"), ("`p|q`", "r")))


class InlineTest(unittest.TestCase):
    def test_bold_wraps_code_spans(self):
        self.assertEqual(render_inline("**a `b` c**"), "<strong>a <code>b</code> c</strong>")

    def test_link_url_cannot_break_out_of_href(self):
        out = render_inline('[x](a"onmouseover="alert(1))')
        self.assertNotIn('"onmouseover', out)
        self.assertIn("&quot;", out)

    def test_unsafe_link_renders_its_source_as_text(self):
        self.assertEqual(render_inline("[x](javascript:alert(1))"), "[x](javascript:alert(1))")

    def test_link_url_holding_a_code_span_renders_its_source_as_text(self):
        self.assertEqual(
            render_inline("[x](`javascript:alert(1)`)"), "[x](<code>javascript:alert(1)</code>)"
        )
        out = render_inline('[x](`a"onmouseover=alert(1)//`)')
        self.assertEqual(out, '[x](<code>a"onmouseover=alert(1)//</code>)')
        self.assertNotIn("<a ", out)

    def test_bold_cannot_pair_across_a_rejected_link(self):
        self.assertEqual(render_inline("**[a**](javascript:x) b"), "**[a**](javascript:x) b")
        self.assertEqual(render_inline("[**a**](javascript:x)"), "[**a**](javascript:x)")
        self.assertEqual(
            render_inline("**see [x](javascript:y)**"), "<strong>see [x](javascript:y)</strong>"
        )

    def test_safe_link_targets_stay_links(self):
        for url in ("https://a.b/c?d=1&e=2", "http://a", "#top", "../x.md", "x.md"):
            self.assertIn("<a href=", render_inline(f"[l]({url})"))

    def test_escapes_then_renders(self):
        self.assertEqual(render_inline("a <b> **c** `<d>` [e](f)"),
                         'a &lt;b&gt; <strong>c</strong> <code>&lt;d&gt;</code> <a href="f">e</a>')

    def test_bold_inside_code_stays_literal(self):
        self.assertEqual(render_inline("`**x**`"), "<code>**x**</code>")

    def test_prose_hash_is_12_hex_of_stripped_sha256(self):
        self.assertEqual(prose_hash("  Hello  "), prose_hash("Hello"))
        self.assertRegex(prose_hash("Hello"), r"^[0-9a-f]{12}$")


class FixWaveInlineTest(unittest.TestCase):
    def test_double_backtick_span_holds_single_backticks_and_stays_literal(self):
        self.assertEqual(render_inline("``a `b` c``"), "<code>a `b` c</code>")
        self.assertEqual(render_inline("`` **x** [a](b) ``"), "<code>**x** [a](b)</code>")

    def test_bold_spans_a_line_break(self):
        self.assertEqual(render_inline("**a\nb**"), "<strong>a\nb</strong>")

    def test_stray_bold_marker_does_not_pair_with_a_later_line(self):
        self.assertEqual(render_inline("a ** b\nc **d**"), "a ** b\nc <strong>d</strong>")
        self.assertEqual(render_inline("x **\n**y**"), "x **\n<strong>y</strong>")

    def test_bold_does_not_open_inside_a_word(self):
        self.assertEqual(
            render_inline("2**8 bytes\nsee **Note**"), "2**8 bytes\nsee <strong>Note</strong>"
        )
        self.assertEqual(render_inline("(**a**)"), "(<strong>a</strong>)")

    def test_bold_markers_next_to_spaces_stay_literal(self):
        self.assertEqual(render_inline("** a **"), "** a **")
        self.assertEqual(render_inline("**a ** b**"), "<strong>a ** b</strong>")

    def test_bold_markers_in_a_link_url_stay_in_the_href(self):
        self.assertEqual(render_inline("[a](http://x/**b**)"), '<a href="http://x/**b**">a</a>')

    def test_bold_in_a_link_label_and_around_a_link_still_renders(self):
        self.assertEqual(render_inline("[**a**](u)"), '<a href="u"><strong>a</strong></a>')
        self.assertEqual(render_inline("**a [b](u) c**"), '<strong>a <a href="u">b</a> c</strong>')

    def test_bold_across_a_link_boundary_stays_literal(self):
        self.assertEqual(render_inline("**[a**](u)"), '**<a href="u">a**</a>')
        self.assertEqual(render_inline("[**a](u) b**"), '<a href="u">**a</a> b**')
        self.assertEqual(render_inline("**a [b** c](u)"), '**a <a href="u">b** c</a>')

    def test_link_label_keeps_code_and_bold(self):
        self.assertEqual(
            render_inline("[`x` **y**](u)"), '<a href="u"><code>x</code> <strong>y</strong></a>'
        )
        self.assertEqual(render_inline("[`**x**`](u)"), '<a href="u"><code>**x**</code></a>')

    def test_relative_and_upper_case_http_links_stay_links(self):
        self.assertEqual(render_inline("[s](x.md#step:1)"), '<a href="x.md#step:1">s</a>')
        self.assertEqual(render_inline("[s](HTTPS://a.b)"), '<a href="HTTPS://a.b">s</a>')
        self.assertEqual(render_inline("[s](../a.md?q=a:b)"), '<a href="../a.md?q=a:b">s</a>')
        self.assertNotIn("<a ", render_inline("[s](a\x01b)"))

    def test_other_schemes_and_hidden_schemes_never_run(self):
        import html
        import re
        for src in ("[s](JavaScript:x)", "[s](data:text/html,x)", "[s](mailto:a@b)"):
            self.assertEqual(render_inline(src), src)
        for src in ("[s](java&#9;script:x)", "[s](&#106;avascript:x)", "[s](javascript&colon;x)"):
            for href in re.findall(r'href="([^"]*)"', render_inline(src)):
                seen = re.sub(r"[\t\n\r]", "", html.unescape(href)).strip("".join(map(chr, range(0x21))))
                self.assertNotRegex(seen, r"(?i)^javascript:")
        self.assertEqual(render_inline("[s](java&#9;script:x)"), '<a href="java&amp;#9;script:x">s</a>')
        self.assertEqual(render_inline("[s](&#106;avascript:x)"), '<a href="&amp;#106;avascript:x">s</a>')
        self.assertEqual(render_inline("[s](javascript&colon;x)"), '<a href="javascript&amp;colon;x">s</a>')

    def test_nul_in_text_cannot_forge_a_placeholder(self):
        self.assertEqual(render_inline("a \x007\x00 b"), "a �7� b")
        self.assertEqual(render_inline("`a` \x000\x00"), "<code>a</code> �0�")

    def test_network_path_links_render_their_source_as_text(self):
        for src in (
            "[a](//host/p)", "[a](///host/p)", r"[a](\\host\p)", r"[a](/\host)", r"[a](\/host)",
        ):
            self.assertEqual(render_inline(src), src)

    def test_empty_link_renders_its_source_as_text(self):
        self.assertEqual(render_inline("[s]()"), "[s]()")

    def test_single_slash_and_inner_double_slash_links_stay_links(self):
        for url in ("/a/b", "a//b", "https://h//p"):
            self.assertEqual(render_inline(f"[s]({url})"), f'<a href="{url}">s</a>')


    def test_author_typed_amp_in_a_url_is_one_ampersand(self):
        href = '<a href="https://x/?a=1&amp;b=2">s</a>'
        self.assertEqual(render_inline("[s](https://x/?a=1&amp;b=2)"), href)
        self.assertEqual(render_inline("[s](https://x/?a=1&b=2)"), href)

    def test_only_one_amp_level_is_decoded(self):
        self.assertEqual(
            render_inline("[s](java&amp;#9;script:x)"), '<a href="java&amp;#9;script:x">s</a>'
        )
        self.assertEqual(render_inline("[s](&amp;amp;x)"), '<a href="&amp;amp;x">s</a>')


class TableRowTest(unittest.TestCase):
    def rows(self, markdown):
        return parse_blocks(markdown)[0].rows

    def test_dash_row_in_the_body_is_kept(self):
        self.assertEqual(
            self.rows("| A | B |\n|---|:-:|\n| - | - |\n| x | y |"),
            (("A", "B"), ("-", "-"), ("x", "y")),
        )

    def test_blank_header_row_is_kept(self):
        self.assertEqual(self.rows("| | |\n|---|---|\n| a | b |"), (("", ""), ("a", "b")))

    def test_first_row_is_never_the_delimiter(self):
        self.assertEqual(self.rows("|---|"), (("---",),))
        self.assertEqual(self.rows("|---|\n| a |"), (("---",), ("a",)))


if __name__ == "__main__":
    unittest.main()
