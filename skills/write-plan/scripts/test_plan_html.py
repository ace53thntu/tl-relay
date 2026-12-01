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

    def test_prompt_is_the_preamble_then_the_brief(self):
        import subprocess
        brief = HERE.parent.parent / "run-plan" / "scripts" / "task-brief"
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d) / "b.md"
            subprocess.run(["bash", str(brief), str(HERE / "fixtures" / "plan.md"), "1", str(out)], check=True,
                           capture_output=True)
            self.assertEqual(self.prompts["1"], plan_html.PREAMBLE + "\n\n" + out.read_text())
        self.assertEqual(self.prompts["1"].count("## Global Constraints"), 1)

    def test_plan_without_constraints_gets_no_constraints_heading(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text("# P\n\n## Task 1: x\n\nhi\n", encoding="utf-8")
            prompt = plan_html.task_prompts(plan)["1"]
        self.assertEqual(prompt, plan_html.PREAMBLE + "\n\n## Task 1: x\n\nhi\n")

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

    def test_bom_plan_gets_a_prompt_for_a_task_on_line_1(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_bytes("\ufeff## Task 1: x\n\nhi\n".encode())
            prompt = plan_html.task_prompts(plan)["1"]
        self.assertEqual(prompt, plan_html.PREAMBLE + "\n\n## Task 1: x\n\nhi\n")

    def test_main_gives_a_bom_plan_its_copy_prompt(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_bytes("\ufeff## Task 1: x\n\nhi\n".encode())
            self.assertEqual(plan_html.main([str(plan)]), 0)
            self.assertEqual((pathlib.Path(d) / "p.html").read_text().count('class="copy-prompt"'), 1)

    def test_list_prose_of_a_bom_plan_carries_no_bom(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_bytes("\ufeffIntro line.\n\n## Task 1: x\n\nhi\n".encode())
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(plan_html.main([str(plan), "--list-prose"]), 0)
        self.assertNotIn("\ufeff", out.getvalue())
        self.assertIn("Intro line.", out.getvalue())

class WideningTest(unittest.TestCase):
    PLAN = (
        "# T\n\n## Global Constraints\n\n- c\n\n#### Task 2.1: c\n\n"
        "### Task 3B: a\n\n- [x] **Step 1: done**\n\n"
        "## Task A1: b\n\n- [X] **Step 1: also**\n\n"
        "### Task: no id\n\n### Task notes\n\n### Tasks 4\n"
    )

    def test_checked_boxes_make_step_cards_without_the_checkbox(self):
        page = plan_html.render_page(self.PLAN)
        self.assertEqual(page.count('class="step-card"'), 2)
        self.assertNotIn("[x]", page)
        self.assertNotIn("[X]", page)
        self.assertIn('<p class="step-title"><strong>Step 1: done</strong></p>', page)

    def test_sibling_task_headings_of_any_level_and_id_shape_get_a_card_and_a_prompt(self):
        page = plan_html.render_page(self.PLAN)
        self.assertEqual(page.count('<section class="task-card">'), 3)
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(self.PLAN)
            self.assertEqual(sorted(plan_html.task_prompts(plan)), ["2.1", "3B", "A1"])


class BoundsTest(unittest.TestCase):
    def test_constraints_stop_at_the_next_heading_of_any_level(self):
        prompts = plan_html.task_prompts(HERE / "fixtures" / "plan.md")
        self.assertNotIn("### Task 2", prompts["1"])
        self.assertEqual(prompts["1"].count("### Task 1"), 1)

    def test_subheading_inside_a_task_keeps_one_card_holding_the_step(self):
        md = "# T\n\n## Task 1: a\n\n### Notes\n\n- [ ] **Step 1: go**\n"
        page = plan_html.render_page(md)
        self.assertEqual(page.count('<section class="task-card">'), 1)
        card = page[page.index('<section class="task-card">'):]
        self.assertLess(card.index('<div class="step-card">'), card.index("</section>"))

    def test_nested_task_heading_has_no_card_prompt_or_task_brief_run(self):
        md = "# T\n\n## Plan\n\n### Task 1: a\n\n#### Task 1.1: b\n\ntext\n"
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(md)
            prompts = plan_html.task_prompts(plan)
        self.assertEqual(list(prompts), ["1"])
        page = plan_html.render_page(md, prompts=prompts)
        self.assertEqual(page.count('<section class="task-card">'), 1)
        self.assertEqual(page.count('<button class="copy-prompt"'), 1)


class MissingBriefTest(unittest.TestCase):
    def render_with(self, **patches):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(FIXTURE)
            err = io.StringIO()
            with mock.patch.multiple(plan_html, **patches), contextlib.redirect_stderr(err):
                rc = plan_html.main([str(plan)])
            return rc, err.getvalue(), (pathlib.Path(d) / "p.html").read_text()

    def test_missing_task_brief_renders_without_prompts_and_warns(self):
        rc, err, page = self.render_with(TASK_BRIEF=HERE / "no-such-task-brief")
        self.assertEqual(rc, 0)
        self.assertNotIn("copy-prompt", page.replace(".copy-prompt", ""))
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_missing_bash_renders_without_prompts_and_warns(self):
        from unittest import mock
        with mock.patch.object(plan_html.shutil, "which", return_value=None):
            rc, err, page = self.render_with(TASK_BRIEF=plan_html.TASK_BRIEF)
        self.assertEqual(rc, 0)
        self.assertEqual(page.count('<button class="copy-prompt"'), 0)
        self.assertEqual(len(err.strip().splitlines()), 1)


class RoundTwoTest(unittest.TestCase):
    def prompts_of(self, md):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "p.md"
            plan.write_text(md)
            return plan_html.task_prompts(plan)

    def test_deep_heading_inside_a_card_keeps_later_steps_in_it(self):
        md = ("# T\n\n## Task 1: a\n\n- [ ] **Step 1: one**\n\n##### detail\n\n"
              "- [ ] **Step 2: two**\n")
        page = plan_html.render_page(md)
        card = page[page.index('<section class="task-card">'):]
        self.assertEqual(card.split("</section>")[0].count('class="step-card"'), 2)

    def test_constraints_keep_their_subsections_but_stop_at_the_first_task(self):
        md = ("# T\n\n## Global Constraints\n\n- top\n\n### Paths\n\nsub text\n\n"
              "### Task 1: a\n\nx\n\n### Task 2: b\n\ny\n")
        prompts = self.prompts_of(md)
        for p in prompts.values():
            self.assertIn("sub text", p.split("### Task")[0])
        self.assertNotIn("### Task 2", prompts["1"])

    def test_constraints_do_not_stop_at_a_rule(self):
        md = "# T\n\n## Global Constraints\n\n- top\n\n---\n\nafter rule\n\n## Task 1: a\n"
        self.assertIn("after rule", self.prompts_of(md)["1"].split("## Task 1")[0])

    def test_deeper_task_with_an_unrelated_id_gets_its_own_card_and_prompt(self):
        md = "# T\n\n## Plan\n\n### Task 1: a\n\nx\n\n#### Task 2: b\n\ny\n"
        self.assertEqual(sorted(self.prompts_of(md)), ["1", "2"])
        page = plan_html.render_page(md, prompts=self.prompts_of(md))
        self.assertEqual(page.count('<section class="task-card">'), 2)

    def test_deeper_task_with_a_sub_id_stays_in_the_card(self):
        md = "# T\n\n## Plan\n\n### Task 1: a\n\n#### Task 1.1: b\n\n#### Task 1A: c\n"
        self.assertEqual(list(self.prompts_of(md)), ["1"])


class ExtrasTest(unittest.TestCase):
    def setUp(self):
        import json
        self.extras = json.loads((HERE / "fixtures" / "plan.extras.json").read_text())
        self.page = plan_html.render_page(FIXTURE, extras=self.extras)

    def test_flow_draws_one_box_per_step(self):
        self.assertEqual(self.page.count('class="flow-step"'), len(self.extras["flow"]))

    def test_translated_block_carries_both_languages(self):
        from plan_md import render_inline
        vi = next(iter(self.extras["translations"].values()))
        self.assertIn('data-lang="vi"', self.page)
        self.assertIn(render_inline(vi).replace("<code>", '<code lang="en">'), self.page)

    def test_untranslated_block_is_marked_and_shows_english(self):
        self.assertIn('class="untranslated"', self.page)

    def test_untranslated_span_declares_english(self):
        self.assertIn('<span class="untranslated" data-lang="vi" lang="en">', self.page)
        self.assertNotRegex(self.page, r'<span data-lang="vi" lang=')

    def test_code_is_never_wrapped_in_a_language_span(self):
        self.assertNotRegex(self.page, r'<span data-lang="vi">[^<]*<pre')

    def test_flow_without_lang_has_no_toggle(self):
        page = plan_html.render_page(FIXTURE, extras={"flow": [{"en": "Parse"}, {"en": "Render"}]})
        self.assertEqual(page.count('class="flow-step"'), 2)
        self.assertNotIn('class="lang-toggle"', page)

    def test_no_extras_means_no_flow_and_no_toggle(self):
        page = plan_html.render_page(FIXTURE)
        self.assertNotIn('class="flow"', page)
        self.assertNotIn('class="lang-toggle"', page)

    def test_list_prose_prints_hash_and_text(self):
        import json
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(plan_html.main([str(HERE / "fixtures" / "plan.md"), "--list-prose"]), 0)
        units = json.loads(out.getvalue())
        self.assertIn(next(iter(self.extras["translations"])), [u["hash"] for u in units])

    def test_every_listed_unit_round_trips(self):
        units = plan_html.prose_units(FIXTURE)
        extras = {**self.extras, "translations": {h: "x " + h for h, _ in units}}
        page = plan_html.render_page(FIXTURE, extras=extras)
        self.assertNotIn('class="untranslated"', page)
        for h, _ in units:
            self.assertIn("x " + h, page)

    def test_list_item_continuation_is_its_own_unit(self):
        md = "# T\n\n## S\n\n- first line\n\n  second para\n"
        texts = [t for _, t in plan_html.prose_units(md)]
        self.assertIn("first line", texts)
        self.assertIn("second para", texts)

    def test_toc_entry_uses_the_heading_language_spans(self):
        extras = {"flow": [], "lang": "vi", "translations": {}}
        page = plan_html.render_page("# T\n\n## Sec\n", extras=extras)
        self.assertEqual(page.count('<span class="untranslated" data-lang="vi" lang="en">Sec</span>'), 2)

    def test_lang_value_cannot_inject_markup(self):
        with self.assertRaises(ValueError):
            plan_html.render_page(FIXTURE, extras={"flow": [], "lang": '"><script>'})


class ExtrasFixRoundTest(unittest.TestCase):
    def run_main(self, extras_text):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            plan = tmp / "plan.md"
            plan.write_text("# T\n\n## S\n\ntext\n")
            extras = tmp / "e.json"
            extras.write_text(extras_text)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = plan_html.main([str(plan), "--extras", str(extras)])
            return code, err.getvalue(), (tmp / "plan.html").exists()

    def test_html_tag_carries_data_lang_with_extras(self):
        import json
        extras = json.loads((HERE / "fixtures" / "plan.extras.json").read_text())
        page = plan_html.render_page(FIXTURE, extras=extras)
        self.assertIn('<html lang="en" data-lang="en">', page)

    def test_html_tag_has_no_braces_without_extras(self):
        page = plan_html.render_page(FIXTURE)
        tag = re.search(r"<html[^>]*>", page).group(0)
        self.assertNotIn("{", tag)
        self.assertNotIn("}", tag)

    def test_untranslated_has_a_visible_mark_rule(self):
        self.assertIn(".untranslated", (HERE / "assets" / "page.css").read_text())

    def test_non_object_extras_exit_2(self):
        for text in ("[1]", '"vi"'):
            code, err, wrote = self.run_main(text)
            self.assertEqual(code, 2)
            self.assertIn("extras must be a JSON object", err)
            self.assertFalse(wrote)

    def test_lang_en_is_rejected(self):
        code, err, wrote = self.run_main('{"flow": [], "lang": "EN"}')
        self.assertEqual((code, wrote), (2, False))
        self.assertIn("lang", err)

    def test_translations_must_be_string_object(self):
        for text in ('{"lang": "vi", "translations": []}', '{"lang": "vi", "translations": {"a": 1}}'):
            code, err, wrote = self.run_main(text)
            self.assertEqual((code, wrote), (2, False))
            self.assertIn("translations", err)


def _task(body):
    return "# T\n\n**Goal:** g\n\n## Tasks\n\n### Task 1: A\n\n" + body


class FixWavePageTest(unittest.TestCase):
    def test_wrapped_item_line_joins_the_first_line(self):
        md = _task("- **Do a\n  thing** now\n")
        page = plan_html.render_page(md)
        self.assertIn("<li><strong>Do a thing</strong> now</li>", page)
        self.assertIn("**Do a thing** now", [t for _, t in plan_html.prose_units(md)])

    def test_nested_list_under_an_item_is_not_joined(self):
        page = plan_html.render_page(_task("- top\n  - child\n"))
        self.assertIn("<li>top<ul><li>child</li></ul></li>", page)

    def test_consecutive_step_lines_each_open_a_card(self):
        page = plan_html.render_page(
            _task("- [ ] **Step 1: a**\n- [ ] **Step 2: b**\n  - note\n- [ ] **Step 3: c**\n")
        )
        self.assertEqual(page.count('class="step-card"'), 3)
        self.assertIn("<ul><li>note</li></ul></div>", page)

    def test_ordered_list_after_a_fence_keeps_its_number(self):
        page = plan_html.render_page(_task("1. a\n\n```\nx\n```\n\n2. b\n\n7. c\n"))
        self.assertIn('<ol start="2"><li>b</li></ol>', page)
        self.assertIn("<ol><li>a</li></ol>", page)

    def test_rule_between_tasks_sits_outside_the_step_card(self):
        page = plan_html.render_page(_task("- [ ] **Step 1: a**\n\n---\n\n### Task 2: B\n"))
        self.assertIn("</div><hr>", page)

    def test_flow_arrow_is_not_inside_a_box(self):
        page = plan_html.render_page(
            "# T\n\n**Goal:** g\n\n## Tasks\n", extras={"flow": [{"en": "A"}, {"en": "B"}]}
        )
        self.assertIn('<div class="flow-item"><div class="flow-step">A</div></div>', page)
        self.assertNotIn(".flow-step + .flow-step::before", page)


class FixWaveAssetsTest(unittest.TestCase):
    def setUp(self):
        self.css = (plan_html.ASSETS / "page.css").read_text()
        self.js = (plan_html.ASSETS / "page.js").read_text()

    def test_inline_code_wraps_but_pre_code_does_not(self):
        self.assertRegex(self.css, r"(?m)^code \{[^}]*overflow-wrap: anywhere")
        self.assertRegex(self.css, r"\.code pre code \{[^}]*overflow-wrap: normal")

    def test_table_wrap_shows_a_scroll_cue(self):
        self.assertRegex(self.css, r"\.table-wrap \{[^}]*linear-gradient")

    def test_toc_hides_the_not_translated_mark(self):
        self.assertIn("nav#toc .untranslated::after { content: none; }", self.css)

    def test_apply_sets_the_root_lang(self):
        self.assertIn('root.setAttribute("lang", code);', self.js)

    def test_apply_sets_the_title_from_the_visible_h1(self):
        self.assertIn('var h1 = document.querySelector("main h1");', self.js)
        self.assertIn("h1.querySelector('span[data-lang=\"' + code + '\"]') || h1", self.js)
        self.assertIn("if (shown) document.title = shown.textContent.trim();", self.js)

    def test_table_cell_code_stays_on_one_line(self):
        block = re.search(r"td code, th code \{([^}]*)\}", self.css)
        self.assertIsNotNone(block)
        for declaration in ("overflow-wrap: normal;", "word-break: normal;", "white-space: nowrap;"):
            self.assertIn(declaration, block.group(1))

    def test_toggle_buttons_show_the_language_name(self):
        self.assertIn('new Intl.DisplayNames([code], { type: "language" }).of(code)', self.js)
        self.assertIn("name.charAt(0).toLocaleUpperCase(code) + name.slice(1)", self.js)

    def test_table_shadows_take_the_surface_colour(self):
        self.assertRegex(self.css, r"(?m)^:root \{[^}]*--surface: var\(--bg\)")
        self.assertRegex(self.css, r"\.task-card, \.step-card \{[^}]*--surface: var\(--card\)")
        self.assertRegex(self.css, r"\.step-card \{ --surface: var\(--bg\); \}")
        wrap = re.search(r"\.table-wrap \{\s*background:[^}]*\}", self.css).group(0)
        self.assertEqual(wrap.count("var(--surface)"), 4)
        self.assertNotIn("var(--bg)", wrap)
        self.assertRegex(self.css, r"\.task-card, \.step-card \{[^}]*background: var\(--surface\)")
        self.assertGreater(self.css.index(".step-card { --surface: var(--bg); }"), self.css.index(".task-card, .step-card {"))


class ChromeLangTest(unittest.TestCase):
    def setUp(self):
        import json
        extras = json.loads((HERE / "fixtures" / "plan.extras.json").read_text())
        prompts = plan_html.task_prompts(HERE / "fixtures" / "plan.md")
        self.page = plan_html.render_page(FIXTURE, prompts=prompts, extras=extras)

    def test_fixed_english_chrome_declares_english(self):
        self.assertIn('<section id="how-to-run" lang="en">', self.page)
        self.assertIn('<h2 lang="en">Contents</h2>', self.page)
        self.assertEqual(self.page.count('<button class="copy-prompt" type="button" lang="en">'), 2)

    def test_code_blocks_and_tables_declare_english(self):
        self.assertEqual(self.page.count('<div class="code" lang="en">'), self.page.count("<pre"))
        self.assertEqual(self.page.count('<div class="table-wrap" lang="en">'), self.page.count("<table"))
        self.assertGreater(self.page.count("<table"), 0)

    def test_inline_code_in_translated_prose_declares_english(self):
        self.assertIn('<code lang="en">plan.md</code>', self.page)

    def test_toggle_buttons_declare_their_language(self):
        self.assertIn('<button type="button" data-set-lang="en" lang="en">en</button>', self.page)
        self.assertIn('<button type="button" data-set-lang="vi" lang="vi">vi</button>', self.page)

    def test_chrome_declares_english_without_extras(self):
        self.assertIn('<section id="how-to-run" lang="en">', plan_html.render_page(FIXTURE))


class ServerTitleTest(unittest.TestCase):
    def test_title_drops_inline_markup(self):
        page = plan_html.render_page("# **Bold** [link](u) `code` plan\n")
        self.assertIn("<title>Bold link code plan</title>", page)

    def test_title_escapes_text_once(self):
        page = plan_html.render_page("# a < b & `c<d>`\n")
        self.assertIn("<title>a &lt; b &amp; c&lt;d&gt;</title>", page)


class TocAnchorTest(unittest.TestCase):
    def test_heading_link_stays_in_the_heading_but_not_in_the_toc(self):
        page = plan_html.render_page("# P\n\n## See [spec](spec.md)\n")
        nav, body = page.split("</nav>", 1)
        nav = nav[nav.index('<nav id="toc">'):]
        self.assertNotIn('href="spec.md"', nav)
        self.assertIn(">See spec</a></li>", nav)
        self.assertIn('<a href="spec.md">spec</a>', body)


class EmptyItemTest(unittest.TestCase):
    def test_list_holding_only_an_empty_item_renders(self):
        self.assertIn("<ul><li></li></ul>", plan_html.render_page("# P\n\n- \n"))
        self.assertIn("<ol><li></li></ol>", plan_html.render_page("# P\n\n1. \n"))
        self.assertIn("<ul><li></li></ul><p>x</p>", plan_html.render_page("# P\n\n- \n\nx\n"))

    def test_empty_item_after_a_step_renders(self):
        page = plan_html.render_page("# P\n\n## Task 1: x\n\n- [ ] **Step 1: a**\n- \n")
        self.assertIn("<strong>Step 1: a</strong></p><ul><li></li></ul></div>", page)

    def test_nested_empty_item_is_a_nested_list(self):
        for nested in ("  - ", "  -", "  *"):
            page = plan_html.render_page(f"# P\n\n- a\n{nested}\n")
            self.assertIn("<ul><li>a<ul><li></li></ul></li></ul>", page)
        self.assertIn("<li>a<ol><li></li></ol></li>", plan_html.render_page("# P\n\n- a\n  1. \n"))
        page = plan_html.render_page("# P\n\n- a\n  -\n  b\n")
        self.assertIn("<li>a<ul><li></li></ul><p>b</p></li>", page)

    def test_nested_empty_item_stays_out_of_a_step_title(self):
        page = plan_html.render_page("# P\n\n## Task 1: x\n\n- [ ] **Step 1: a**\n  - \n")
        self.assertIn("<strong>Step 1: a</strong></p><ul><li></li></ul></div>", page)

    def test_bare_bullet_is_an_item(self):
        self.assertIn("<ul><li></li></ul>", plan_html.render_page("# P\n\n-\n"))
        page = plan_html.render_page("# P\n\n- a\n-\n- b\n")
        self.assertIn("<ul><li>a</li><li></li><li>b</li></ul>", page)

    def test_bare_number_and_bullet_inside_prose_stay_text(self):
        self.assertIn("<li>see 5.</li>", plan_html.render_page("# P\n\n- see\n  5.\n"))
        self.assertIn("<p>x\n-\ny</p>", plan_html.render_page("# P\n\nx\n-\ny\n"))


class HeadingIdTest(unittest.TestCase):
    def test_link_target_stays_out_of_the_id(self):
        page = plan_html.render_page("# P\n\n## See [spec](https://e.com/q) `a<b>`\n")
        self.assertIn('<h2 id="see-spec-a-b">', page)
        self.assertIn('href="#see-spec-a-b"', page)

    def test_same_visible_text_still_gets_two_ids(self):
        page = plan_html.render_page("# P\n\n## [a](x.md)\n\n## [a](y.md)\n")
        self.assertIn('<h2 id="a">', page)
        self.assertIn('<h2 id="a-2">', page)


class NulTest(unittest.TestCase):
    def test_code_block_shows_the_replacement_character(self):
        page = plan_html.render_page("# P\n\n```\na\x00b\n```\n")
        self.assertNotIn("\x00", page)
        self.assertIn("<code>a�b</code>", page)

    def test_prompt_given_to_the_page_holds_no_nul(self):
        page = plan_html.render_page("# P\n\n## Task 1: x\n", prompts={"1": "a\x00b"})
        self.assertNotIn("\x00", page)
        self.assertIn('<template class="prompt">a�b</template>', page)

    def test_prompt_keeps_the_text_after_a_nul(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "brief.md"
            plan.write_text("# P\n\n## Task 1: x\n\nhi a\x00b end\n", encoding="utf-8")
            self.assertIn("hi a�b end", plan_html.task_prompts(plan)["1"])

    def test_nul_in_global_constraints_is_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "plan.md"
            plan.write_text("# P\n\n## Global Constraints\n\n- c\x00d\n\n## Task 1: x\n\nhi\n", encoding="utf-8")
            prompt = plan_html.task_prompts(plan)["1"]
        self.assertIn("c�d", prompt)
        self.assertNotIn("\x00", prompt)

    def test_task_brief_error_names_the_plan_path(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "plan.md"
            plan.write_text("# P\n\n## Task 1: x\n\na\x00b\n", encoding="utf-8")
            stub = pathlib.Path(d) / "stub"
            stub.write_text("printf '%s\\n' \"$1\" >&2\nexit 4\n", encoding="utf-8")
            with mock.patch.object(plan_html, "TASK_BRIEF", stub):
                with self.assertRaises(ValueError) as ctx:
                    plan_html.task_prompts(plan)
        self.assertEqual(str(ctx.exception), f"task-brief failed for task 1: {plan}")


class TableRowPageTest(unittest.TestCase):
    def test_separator_only_table_renders_a_header_cell(self):
        self.assertIn("<th>---</th>", plan_html.render_page("# P\n\n|---|\n"))


class TitlePlacementTest(unittest.TestCase):
    def test_blocks_before_the_title_come_before_it(self):
        page = plan_html.render_page("lead\n\n# P\n\nintro\n\n## A\n")
        self.assertIn("<p>lead</p><h1>P</h1><p>intro</p>", page)

    def test_h1_after_the_first_h2_prints_once_in_place(self):
        page = plan_html.render_page("x\n\n## A\n\n# P\n\ny\n")
        self.assertEqual(page.count("<h1>"), 1)
        self.assertIn("<main><p>x</p>", page)
        self.assertIn('<h2 id="a">A</h2><h1>P</h1><p>y</p>', page)
        self.assertIn("<title>P</title>", page)

    def test_second_h1_before_the_first_h2_stays_in_the_intro(self):
        page = plan_html.render_page("# P\n\ni\n\n# Q\n\n## A\n")
        self.assertIn("<h1>P</h1><p>i</p><h1>Q</h1>", page)


class BriefWarningTest(unittest.TestCase):
    BLOCK = "```\n```py\ny\n```\n"

    def run_main(self, text, *flags):
        with tempfile.TemporaryDirectory() as d:
            plan = pathlib.Path(d) / "plan.md"
            plan.write_text(text, encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                code = plan_html.main([str(plan), *flags])
            page = plan.with_suffix(".html")
            return code, err.getvalue(), plan, page.read_text(encoding="utf-8") if page.exists() else ""

    def warning(self, tid, plan, line, opened):
        return (
            f"plan_html: task {tid}: task-brief: warning: line {line} of {plan} carries an info "
            f"string inside the code fence opened at line {opened}, so it does not close that "
            "fence; check both lines, because a wrong fence can hide, fold or cut short a task\n"
        )

    def test_a_task_brief_warning_prints_with_its_task(self):
        code, err, plan, page = self.run_main(f"# P\n\n## S\n\n### Task 1: a\n\n{self.BLOCK}\n### Task 2: b\n\nx\n")
        self.assertEqual((code, err), (0, self.warning("1", plan, 8, 7)))
        self.assertEqual(page.count('<button class="copy-prompt"'), 2)
        self.assertNotIn("task-brief: warning", page)
        self.assertNotIn(str(plan), page)

    def test_each_warned_task_prints_its_own_line(self):
        code, err, plan, page = self.run_main(
            f"# P\n\n## S\n\n### Task 1: a\n\n{self.BLOCK}\n### Task 2: b\n\n{self.BLOCK}"
        )
        self.assertEqual((code, err), (0, self.warning("1", plan, 8, 7) + self.warning("2", plan, 15, 14)))

    def test_every_warning_of_one_task_prints_and_other_stderr_does_not(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            stub = pathlib.Path(d) / "stub"
            stub.write_text(
                "printf '%s\\n' 'task-brief: warning: one' 'bash: warning: setlocale: x' 'task-brief: warning: two' >&2\n"
                "printf 'brief\\n' >\"$3\"\n",
                encoding="utf-8",
            )
            with mock.patch.object(plan_html, "TASK_BRIEF", stub):
                code, err, plan, page = self.run_main("# P\n\n## S\n\n### Task 1: a\n\nx\n")
        self.assertEqual(code, 0)
        self.assertEqual(
            err, "plan_html: task 1: task-brief: warning: one\nplan_html: task 1: task-brief: warning: two\n"
        )

    def hidden(self, tid, plan, line, opened):
        return (
            f"plan_html: warning: the Task {tid} heading at line {line} of {plan} is inside the code "
            f"fence opened at line {opened}, so the page shows no task for it; close that fence "
            "before the heading unless the heading is sample text\n"
        )

    def test_a_task_hidden_before_the_first_task_prints(self):
        code, err, plan, page = self.run_main(
            "---\ntype: P\n---\n\n# P\n\n## S\n\n```bash\nls\n\n### Task 1: a\n\n```py\nx\n```\n\n### Task 2: b\n\ny\n"
        )
        self.assertEqual((code, err), (0, self.hidden("1", plan, 12, 9)))
        self.assertEqual(page.count('<button class="copy-prompt"'), 1)

    def test_a_wrong_four_marker_fence_that_hides_a_task_prints(self):
        code, err, plan, page = self.run_main(
            "# P\n\n````md\nx\n\n### Task 1: a\n\n````md\nq\n````\n\n### Task 2: b\n\ny\n"
        )
        self.assertEqual((code, err), (0, self.hidden("1", plan, 6, 3)))

    def test_a_plan_whose_every_task_is_hidden_prints_each(self):
        code, err, plan, page = self.run_main(
            "# P\n\n```\nls\n\n### Task 1: a\n\n```\nx\n```\n\n### Task 2: b\n\n```\n"
        )
        self.assertEqual((code, err), (0, self.hidden("1", plan, 6, 3) + self.hidden("2", plan, 12, 10)))

    def test_a_task_hidden_in_another_task_prints_both_warnings(self):
        code, err, plan, page = self.run_main("# P\n\n### Task 1: a\n\n```\nx\n\n### Task 2: b\n\n```\n")
        self.assertEqual(code, 0)
        self.assertEqual(
            err,
            f"plan_html: task 1: task-brief: warning: the Task 2 heading at line 8 of {plan} is inside "
            "the code fence opened at line 5, so it starts no task; close that fence before the "
            "heading unless the heading is sample text\n" + self.hidden("2", plan, 8, 5),
        )

    def test_sample_task_headings_print_no_warning(self):
        for block in (
            "```\n### Task 1: sample\n```\n",
            "```\n### Task N: sample\n```\n",
            "````md\n### Task 9: sample\n````\n",
            "~~~~\n### Task 9: sample\n~~~~\n",
            "````md\n  ````md\n### Task 9: sample\n````\n",
            "### Task 2: b\n\n#### Task 2.a: c\n\n```\n### Task 2.a: sample\n```\n",
        ):
            with self.subTest(block=block):
                code, err, plan, page = self.run_main(f"# P\n\n{block}\n### Task 1: a\n\nx\n")
                self.assertEqual((code, err), (0, ""))

    def test_a_hidden_task_prints_without_task_brief(self):
        from unittest import mock
        with mock.patch.object(plan_html, "TASK_BRIEF", HERE / "gone"):
            code, err, plan, page = self.run_main("# P\n\n```\n### Task 1: a\n```\n")
        self.assertEqual(code, 0)
        self.assertTrue(err.endswith(self.hidden("1", plan, 4, 3)), err)

    def test_list_prose_prints_no_hidden_task(self):
        code, err, plan, page = self.run_main("# P\n\n```\n### Task 1: a\n```\n", "--list-prose")
        self.assertEqual((code, err, page), (0, "", ""))

    def test_a_clean_plan_prints_no_warning(self):
        code, err, plan, page = self.run_main(FIXTURE)
        self.assertEqual((code, err), (0, ""))

    def test_list_prose_prints_no_warning(self):
        code, err, plan, page = self.run_main(f"# P\n\n## S\n\n### Task 1: a\n\n{self.BLOCK}", "--list-prose")
        self.assertEqual((code, err, page), (0, "", ""))
