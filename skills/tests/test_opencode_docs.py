import pathlib, unittest

SKILLS = pathlib.Path(__file__).resolve().parents[1]


class OpenCodePromptTest(unittest.TestCase):
    def setUp(self):
        self.text = (SKILLS / "run-plan/opencode-prompt.md").read_text()

    def test_has_every_placeholder(self):
        for ph in ("[TASK]", "[BRIEF_FILE]", "[REPORT_FILE]", "[DIRECTORY]", "[CONTEXT]"):
            self.assertIn(ph, self.text)

    def test_drops_agent_header_and_spawn_rules(self):
        for gone in ("Agent call", "subagent_type", "model:", "## Work alone"):
            self.assertNotIn(gone, self.text)

    def test_keeps_report_and_reply_contract(self):
        for kept in ("**Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT", "TDD Evidence", "## Fix rounds"):
            self.assertIn(kept, self.text)

    def test_one_shot_questions_become_needs_context(self):
        self.assertIn("NEEDS_CONTEXT", self.text)
        self.assertNotIn("Ask before the first edit", self.text)


class RunPlanRulesTest(unittest.TestCase):
    def read(self, rel):
        return (SKILLS / rel).read_text()

    def test_dispatch_branches_on_implementer_and_runs_in_background(self):
        t = self.read("run-plan/SKILL.md")
        for s in ("**Implementer:** opencode", "scripts/opencode_implement.py run", "implementers.opencode",
                  "--allow-repo", "--affects", "--context-file", "run_in_background", "commit identity"):
            self.assertIn(s, t)

    def test_status_table_maps_every_exit_code(self):
        t = self.read("run-plan/SKILL.md")
        for s in ("exit 2", "exit 3", "exit 4", "exit 5"):
            self.assertIn(s, t)

    def test_stop_list_exempts_the_fallback_reset_and_cleans_up(self):
        stops = self.read("run-plan/SKILL.md").split("## Rulings, not stalls")[0]
        self.assertIn("reset --hard <BASE>", stops)
        self.assertIn("opencode_implement.py cleanup", stops)

    def test_fallback_after_two_attempts_with_ledger_lines(self):
        t = self.read("run-plan/references/handling-reports.md")
        for s in ("two OpenCode attempts", "git -C <worktree> reset --hard <BASE>", "opencode attempt <k> failed",
                  "fallback to sonnet", "cleanup --run-dir <workspace> --task <N>"):
            self.assertIn(s, t)

    def test_fix_loop_gives_opencode_one_fix_round_and_no_opus(self):
        t = self.read("run-plan/references/fix-loop.md")
        for s in ("--session", "--message-file", "one fix round", "never escalates to Opus"):
            self.assertIn(s, t)

    def test_resume_reads_fallback_and_session_lines(self):
        t = self.read("run-plan/references/resuming.md")
        for s in ("OpenCode session:", "OpenCode session deleted:", "fallback to sonnet",
                  "opencode_implement.py list", "opencode_implement.py cleanup"):
            self.assertIn(s, t)

    def test_final_review_cleans_up_on_both_exits(self):
        t = self.read("run-plan/references/final-review.md")
        self.assertLess(t.index("opencode_implement.py cleanup"), t.index("rm -rf <workspace>"))
        cap_row = next(l for l in t.splitlines() if l.startswith("| Findings still open"))
        self.assertIn("cleanup", cap_row)
