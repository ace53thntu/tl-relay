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

    def test_fix_round_1_exit_rows_route_to_the_fallback_procedure(self):
        t = self.read("run-plan/SKILL.md")
        rows = {n: next(l for l in t.splitlines() if l.startswith(f"| OpenCode exit {n}")) for n in (2, 3)}
        self.assertIn("fallback procedure", rows[3])
        self.assertIn("started", rows[2])
        self.assertIn("fallback procedure", rows[2])

    def test_stop_conditions_scope_cap_and_cleanup(self):
        stops = self.read("run-plan/SKILL.md").split("## Rulings, not stalls")[0]
        for s in ("after a `fallback to sonnet` line", "git -C <worktree> clean -fd", "before attempt 2",
                  "opencode attempt <k> started", "plan ends", "do not clean up"):
            self.assertIn(s, stops)

    def test_attempt_scoped_review_count(self):
        for rel in ("run-plan/references/fix-loop.md", "run-plan/references/handling-reports.md"):
            t = self.read(rel)
            for s in ("opencode attempt <k> started", "closing review", "fails the attempt"):
                self.assertIn(s, t, rel)
        self.assertIn("full cap", self.read("run-plan/references/fix-loop.md"))

    def test_reset_is_reset_hard_then_clean(self):
        t = self.read("run-plan/references/handling-reports.md")
        self.assertGreaterEqual(t.count("git -C <worktree> clean -fd"), 1)
        self.assertIn("--session <id> --message-file <file>", t)
        self.assertIn("--allow-repo", t)
        self.assertIn("OpenCode session: <id> (task <N>)", t)

    def test_resume_rows_treat_attempt_lines_as_status_lines(self):
        t = self.read("run-plan/references/resuming.md")
        for s in ("`Task <N>: opencode attempt 1 failed", "`Task <N>: opencode attempt 2 failed",
                  "`Task <N>: fallback to sonnet", "opencode attempt <k> started", "list --run-dir <workspace> --task <N>"):
            self.assertIn(s, t)
        finding = t.split("These are finding records")[1]
        self.assertNotIn("opencode attempt", finding)
        self.assertNotIn("fallback to sonnet", finding)

    def test_final_review_cleanup_failure_keeps_workspace(self):
        t = self.read("run-plan/references/final-review.md")
        self.assertIn("exits 4", t)
        self.assertIn("python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>, report", t.replace("`", ""))
