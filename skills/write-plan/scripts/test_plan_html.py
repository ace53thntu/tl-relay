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


class PromptTest(unittest.TestCase):
    def setUp(self):
        self.prompts = plan_html.task_prompts(HERE / "fixtures" / "plan.md")

    def test_one_prompt_per_task(self):
        self.assertEqual(sorted(self.prompts), ["1", "2"])

    def test_prompt_is_preamble_constraints_and_the_task_brief_text(self):
        import subprocess
        brief = HERE.parent.parent / "run-plan" / "scripts" / "task-brief"
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "b.md"
            subprocess.run(["bash", str(brief), str(HERE / "fixtures" / "plan.md"), "1", str(out)], check=True,
                           capture_output=True)
            self.assertTrue(self.prompts["1"].startswith(plan_html.PREAMBLE + "\n\n## Global Constraints\n\n"))
            self.assertTrue(self.prompts["1"].endswith(out.read_text()))

    def test_prompt_carries_the_constraints_body_only(self):
        self.assertIn("- Tests run with **unittest**.", self.prompts["1"])
        self.assertNotIn("### Task 2", self.prompts["1"].split("### Task 1")[0])

    def test_each_task_card_has_a_copy_prompt_button_with_its_prompt(self):
        import html
        page = plan_html.render_page(FIXTURE, prompts=self.prompts)
        self.assertEqual(page.count('class="copy-prompt"'), 2)
        self.assertIn(html.escape(self.prompts["2"]), page)

    def test_main_embeds_the_prompts(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(FIXTURE)
            self.assertEqual(plan_html.main([str(plan)]), 0)
            self.assertEqual((pathlib.Path(d) / "p.html").read_text().count('class="copy-prompt"'), 2)


class WideningTest(unittest.TestCase):
    PLAN = (
        "# T\n\n## Global Constraints\n\n- c\n\n## Task 3B: a\n\n- [x] **Step 1: done**\n\n"
        "#### Task A1: b\n\n- [X] **Step 1: also**\n\n### Task 2.1: c\n\n"
        "### Task: no id\n\n### Task notes\n\n### Tasks 4\n"
    )

    def test_checked_boxes_make_step_cards_without_the_checkbox(self):
        page = plan_html.render_page(self.PLAN)
        self.assertEqual(page.count('class="step-card"'), 2)
        self.assertNotIn("[x]", page)
        self.assertNotIn("[X]", page)
        self.assertIn('<p class="step-title"><strong>Step 1: done</strong></p>', page)

    def test_any_heading_level_and_id_shape_gets_a_card_and_a_prompt(self):
        page = plan_html.render_page(self.PLAN)
        self.assertEqual(page.count('class="task-card"'), 3)
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(self.PLAN)
            self.assertEqual(sorted(plan_html.task_prompts(plan)), ["2.1", "3B", "A1"])
