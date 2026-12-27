import json
import pathlib
import re
import sys
import tempfile
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILLS / "run-plan" / "scripts"))
import red_check
import red_profile


def read(rel):
    return (SKILLS / rel).read_text()


def section(text, start, end):
    begin = text.index(start)
    return text[begin:text.index(end, begin + len(start))]


class RedCheckDocsTest(unittest.TestCase):
    def test_write_plan_steps_commit_the_red_test_before_the_code(self):
        text = read("write-plan/SKILL.md")
        template = section(text, "### Task N:", "### Implementer line")
        steps = re.findall(r"\*\*Step (\d): (\w+)", template)
        self.assertEqual(steps, [("1", "Add"), ("2", "Run"), ("3", "Commit"), ("4", "Implement"), ("5", "Run"), ("6", "Commit")])
        self.assertIn('Expected: FAIL with "AssertionError', template)
        self.assertNotIn("AttributeError", template)

    def test_write_plan_shows_the_exempt_line(self):
        text = read("write-plan/SKILL.md")
        self.assertIn("`**Test-first:** exempt — ", section(text, "### Test-first line", "## Step content"))
        self.assertIn("no behaviour that a caller or a user can observe", read("write-plan/core.md"))

    def test_the_plan_gate_checks_both_directions(self):
        gate = section(read("route-subagents/SKILL.md"), "## Plan gate", "## Implementer readiness")
        self.assertIn("- An exempt `**Test-first:**` line on a task that changes such behaviour", gate)
        self.assertIn("- No `**Test-first:**` line on a task that changes source code and no such behaviour", gate)

    def test_run_plan_has_a_row_for_each_exit_code(self):
        table = section(read("run-plan/SKILL.md"), "**Red check.** With a", "### Step 3")
        rows = re.findall(r"^\| (\d)", table, re.M)
        self.assertEqual(sorted(int(row) for row in rows), sorted(set(red_check.EXITS.values())))
        self.assertIn("| 1 | Send no review package. Open a check round", table)
        self.assertIn("After a second exit 2, follow the row for exit 3", table)
        self.assertIn("| 3 | Go on to the review package. Tell the reviewer that nothing proved the red step |", table)

    def test_run_plan_has_a_ledger_form_for_each_verdict(self):
        text = read("run-plan/SKILL.md")
        for verdict in ("proven", "unchecked", "failed", "exempt", "error"):
            self.assertRegex(text, r"Task <N>: red check %s\b" % verdict)

    def test_the_review_input_covers_each_list(self):
        review = section(read("run-plan/SKILL.md"), "### Step 3", "### Step 4")
        for entry in ("Born-green test", "Removed or changed test line", "Test file that did not run", "Exemption"):
            self.assertIn("| %s | " % entry, review)
        for key in ("born_green", "changed_test_lines", "not_run"):
            self.assertIn("`%s`" % key, review)

    def test_both_prompts_have_a_row_for_each_mark_result(self):
        for rel in ("run-plan/implementer-prompt.md", "run-plan/opencode-prompt.md"):
            text = read(rel)
            for result in ("red", "born_green", "not_red", "unchecked", "error"):
                self.assertIn("| `%s`" % result, text, rel)
            self.assertIn("Skip it when the context says that CI runs it", text, rel)
            self.assertIn("reply NEEDS_CONTEXT before any edit", text, rel)

    def test_the_repair_table_names_each_failure_reason(self):
        repair = section(read("run-plan/references/fix-loop.md"), "## Check round", "## Procedure")
        for reason in ("unproven", "no_mark", "no_red", "not_green"):
            self.assertIn("`%s`" % reason, repair)
        self.assertIn("Task <N>: check round <R>/2 (<reasons>; commits <a7>..<b7>)", read("run-plan/references/fix-loop.md"))

    def test_a_resume_runs_the_check_again(self):
        text = read("run-plan/references/resuming.md")
        self.assertIn("An earlier `red check` line never replaces that run.", text)
        for record in ("  Task <N>: red check …\n", "  Task <N>: check round …\n"):
            self.assertIn(record, text)

    def test_the_config_example_is_a_valid_profile(self):
        entry = section(read("using-tl-relay/config.md"), "red_check:\n", "```")
        fields = re.findall(r"^    (\w+): (.+?)(?=\n    \w|\Z)", entry, re.M | re.S)
        data = {}
        for key, value in fields:
            items = [item.strip() for item in re.sub(r"[\[\]\n\"]", " ", value).split(",")]
            data[key] = items if value.startswith("[") else value.strip()
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "red-check.json"
            path.write_text(json.dumps(data))
            profile = red_profile.load(str(path))
        self.assertIn("CI=1", profile.command)
        self.assertTrue(profile.is_runnable("src/total.test.ts"))
        self.assertFalse(profile.is_runnable("src/total.integration.test.ts"))


if __name__ == "__main__":
    unittest.main()
