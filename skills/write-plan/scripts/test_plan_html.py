import contextlib, io, pathlib, re, tempfile, unittest
import plan_html

HERE = pathlib.Path(__file__).parent
FIXTURE = (HERE / "fixtures" / "plan.md").read_text()


class PageTest(unittest.TestCase):
    def setUp(self):
        self.page = plan_html.render_page(FIXTURE)

    def test_title_comes_from_the_h1(self):
        self.assertIn("<title>Demo Implementation Plan</title>", self.page)

    def test_every_code_block_appears_escaped_byte_for_byte(self):
        import html
        from plan_md import parse_blocks, split_frontmatter
        _, body, first = split_frontmatter(FIXTURE)
        for b in parse_blocks(body, first):
            if b.kind == "code":
                self.assertIn(html.escape(b.text, quote=False), self.page)

    def test_one_card_per_task_and_one_step_card_per_step(self):
        self.assertEqual(self.page.count('class="task-card"'), 2)
        self.assertEqual(self.page.count('class="step-card"'), 2)

    def test_every_code_block_has_a_copy_button(self):
        self.assertEqual(self.page.count('class="copy"'), self.page.count("<pre"))

    def test_page_loads_nothing_external(self):
        for needle in ("<script src=", "<link", "@import", "url(http"):
            self.assertNotIn(needle, self.page)

    def test_how_to_run_section_follows_the_toc(self):
        self.assertLess(self.page.index('id="toc"'), self.page.index('id="how-to-run"'))

    def test_theme_follows_the_viewer(self):
        self.assertIn("prefers-color-scheme: dark", self.page)

    def test_indented_fence_under_a_step_gets_its_own_pre_and_button(self):
        md = "# T\n\n### Task 1: A\n\n- [ ] **Step 1: Run**\n  ```sh\n  ls <x>\n  ```\n"
        page = plan_html.render_page(md)
        self.assertEqual(page.count("<pre"), 1)
        self.assertIn("ls &lt;x&gt;", page)
        self.assertEqual(page.count('class="copy"'), 1)

    def test_rule_renders_as_hr_and_nested_items_as_nested_ul(self):
        page = plan_html.render_page("# T\n\n---\n\n- a\n  - b\n")
        self.assertIn("<hr>", page)
        self.assertIn("<li>a<ul><li>b</li></ul></li>", page)

    def test_markup_in_text_never_reaches_attributes_or_raw_html(self):
        page = plan_html.render_page('# T\n\n## A "q" <b>\n\ntext <script>x</script>\n')
        self.assertNotIn("<script>x", page)
        self.assertNotIn("<b>", page)


class CliTest(unittest.TestCase):
    def test_writes_html_beside_the_plan(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(FIXTURE)
            self.assertEqual(plan_html.main([str(plan)]), 0)
            self.assertTrue((pathlib.Path(d) / "p.html").read_text().startswith("<!doctype html>"))

    def test_unterminated_fence_exits_2_naming_the_line(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text("# T\n\n```bash\nls\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(plan_html.main([str(plan)]), 2)
            self.assertIn("line 3 never closes", err.getvalue())
            self.assertFalse((pathlib.Path(d) / "p.html").exists())
