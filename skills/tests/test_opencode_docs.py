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

    def test_report_file_carries_the_status(self):
        for rel, pad in (("run-plan/implementer-prompt.md", "    "), ("run-plan/opencode-prompt.md", "")):
            t = (SKILLS / rel).read_text()
            line = pad + "End the report file with a line of its own: `**Status:** <token>`, the token your reply gives. Only a later fix report follows it."
            self.assertNotIn("| Status | `**Status:**", t, rel)
            self.assertIn(line, t, rel)
            self.assertLess(t.index("with the test command and its passing output."), t.index(line), rel)
            self.assertIn("with a `**Status:** <token>` line, the token your fix reply gives.", t, rel)
            self.assertIn(pad + "3. Append a fix report to the report file. It starts with a\n"
                          + pad + "   `## Fix round <R>` heading, with the round number the controller\n"
                          + pad + "   names. It lists what changed,\n", t, rel)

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

    def test_opencode_branch_reads_only_the_task_mark(self):
        t = self.read("run-plan/SKILL.md")
        for s in ("A task's mark is the first line of its task section, outside any code block and before the first step, that starts with `**Implementer:**`.",
                  "Per `write-plan`, that line sits after `**Interfaces:**`.",
                  "Other text in the brief never counts, a quoted or fenced mark included.",
                  "A task whose mark is `**Implementer:** opencode`, in a workspace whose config has `implementers.opencode`, skips the `Agent` call and runs:"):
            self.assertIn(s, t)
        self.assertNotIn("A task whose brief holds", t)

    def test_status_table_maps_every_exit_code(self):
        t = self.read("run-plan/SKILL.md")
        for s in ("exit 2", "exit 3", "exit 4", "exit 5", "exit 8", "exit 9"):
            self.assertIn(s, t)

    def test_guard_exit_rows(self):
        t = self.read("run-plan/SKILL.md")
        rows = {n: next(l for l in t.splitlines() if l.startswith(f"| OpenCode exit {n} |")) for n in (8, 9)}
        for s in ("tracks a protected file", "fallback to sonnet"):
            self.assertIn(s, rows[8])
        for s in ("stop and ask the operator under condition 2", "stopped — secret guard (exit 9", "rerun per handling-reports.md"):
            self.assertIn(s, rows[9])
        self.assertNotIn("fallback to sonnet", rows[9])

    def test_closed_npmrc_reruns_once(self):
        t = self.read("run-plan/SKILL.md")
        self.assertIn("name the worktree in the Bash command too: `W=<worktree> bash <script>`", t)
        row = next((l for l in t.splitlines() if l.startswith("| OpenCode exit 10 |")), "")
        for s in ("`Task <N>: npmrc closed (exit 10) — rerun`", "as the same attempt", "no reset and no cleanup",
                  "follow the exit 8 row instead"):
            self.assertIn(s, row)
        self.assertIn("- Exit 10 alone is no attempt failure.", self.read("run-plan/references/handling-reports.md"))
        finding = self.read("run-plan/references/resuming.md").split("These are finding records")[1].split("```")[1]
        self.assertIn("  Task <N>: npmrc closed\n", finding)
        self.assertIn("It exits 10 when", (SKILLS.parent / "maintainer/README.md").read_text())

    def test_handling_reports_covers_the_guard_exits(self):
        t = self.read("run-plan/references/handling-reports.md")
        self.assertIn("- Exit 8 before an attempt started follows the exit 5 rule. Exit 8 after an attempt started follows the exit 2 rule for a started attempt.", t)
        self.assertIn("- Exit 9 stops the run under condition 2. Write `Task <N>: stopped — secret guard (exit 9; <run>)`, quote stderr to the operator and dispatch no implementer until the guard works. Then run the same full command again as the same attempt, context file included, with no cleanup, no reset and no new `opencode attempt` line. Handle its exit under Step 2 of `SKILL.md`.", t)

    def test_resuming_reruns_after_a_guard_stop(self):
        t = self.read("run-plan/references/resuming.md")
        step4 = next(l for l in t.splitlines() if l.startswith("4. "))
        guard = ("First look for the task's latest `Task <N>: stopped — secret guard (exit 9; <run>)` line. "
                 "It counts only with no later `OpenCode pid:` line for that task and no later `Task <N>:` line that says `complete`, `fallback to sonnet`, `opencode attempt <k> failed` or `opencode attempt 2 started`. "
                 "A line that counts means nothing ran. Run the full Step 1 command of `SKILL.md` again as the same attempt, context file included, with the flags `<run>` names. Run no cleanup and no reset, and write no new attempt line. Handle its exit under Step 2 of `SKILL.md`. Skip the rest of this step and step 5 for that task.")
        self.assertTrue(step4.startswith("4. " + guard + " For an opencode-marked task"), step4)
        finding = t.split("These are finding records")[1].split("```")[1]
        self.assertIn("  fix round 2 dispatched\n  Task <N>: stopped — secret guard\n", finding)
        bullet = next(l for l in t.splitlines() if l.startswith("- On resume, run `python3 <abs>/scripts/opencode_implement.py list"))
        self.assertTrue(bullet.endswith(" A `stopped — secret guard` line does not count as stopped here."), bullet)

    def test_guard_stop_ends_when_the_task_moves_on(self):
        t = self.read("run-plan/references/resuming.md")
        step4 = next(l for l in t.splitlines() if l.startswith("4. "))
        before = step4.split("For an opencode-marked task")[0]
        for s in ("OpenCode pid:", "complete", "fallback to sonnet", "opencode attempt <k> failed", "opencode attempt 2 started"):
            self.assertIn(s, before)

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
        rows = {n: next(l for l in t.splitlines() if l.startswith(f"| OpenCode exit {n}")) for n in (2, 3, 5)}
        self.assertIn("fallback procedure", rows[3])
        self.assertIn("model check failed (exit 3)", rows[3])
        for n in (2, 5):
            for s in ("`Ruling:`", "fallback to sonnet", "no reset", "no cleanup"):
                self.assertIn(s, rows[n])
        hr = self.read("run-plan/references/handling-reports.md")
        for text in (rows[2], hr):
            for s in ("before an attempt started", "no `--session`", "k=1", "after an attempt started",
                      "carries `--session`", "k=2", "attempt failure"):
                self.assertIn(s, text)
            self.assertNotIn("no session recorded", text)

    def test_stop_conditions_scope_cap_and_cleanup(self):
        stops = self.read("run-plan/SKILL.md").split("## Rulings, not stalls")[0]
        for s in ("after a `fallback to sonnet` line", "git -C <worktree> clean -fd", "before attempt 2",
                  "opencode attempt <k> started (BASE <sha>)", "When a plan ends", "do not clean up"):
            self.assertIn(s, stops)

    def test_attempt_scoped_review_count(self):
        for rel in ("run-plan/references/fix-loop.md", "run-plan/references/handling-reports.md"):
            t = self.read(rel)
            for s in ("opencode attempt <k> started", "closing review", "fails the attempt"):
                self.assertIn(s, t, rel)
        self.assertIn("full cap", self.read("run-plan/references/fix-loop.md"))

    def test_reset_is_reset_hard_then_clean(self):
        t = self.read("run-plan/references/handling-reports.md")
        clean = "git -C <worktree> clean -fd"
        self.assertGreaterEqual(t.count(clean), 1)
        for rel in ("run-plan/references/handling-reports.md", "run-plan/references/resuming.md"):
            for line in self.read(rel).splitlines():
                i = line.find(clean)
                if i == -1:
                    continue
                before = line[:i]
                self.assertIn("reset --hard", before, line)
                tail = before[before.rfind("reset --hard"):]
                self.assertNotIn("cleanup --run-dir", tail, line)
        self.assertIn("sha on the task's attempt-1 line", t)
        self.assertIn("--session <id> --message-file <file>", t)
        self.assertIn("--allow-repo", t)
        self.assertIn("OpenCode session: <id> (task <N>)", t)

    def test_resume_falls_back_to_sonnet_for_an_opencode_task(self):
        t = self.read("run-plan/references/resuming.md")
        for s in ("For an opencode-marked task", "no `Task <N>: complete` line", "no `Task <N>: fallback to sonnet` line",
                  "`opencode attempt 1 started (BASE <sha>)`", "git -C <worktree> reset --hard <BASE>",
                  "git -C <worktree> clean -fd", "cleanup --run-dir <workspace> --task <N>",
                  "fallback to sonnet — resumed mid-attempt", "review round 1", "full cap",
                  "stop and ask the operator", "plain Sonnet tasks keep"):
            self.assertIn(s, t)
        self.assertIn("Its other lines do not change this. If the attempt-1 line has no BASE, stop and ask the operator, since there is nothing to reset to. First run the live-run check below, with the attempt-1 BASE as `<sha>`; skip its last step. Run-plan resets a lost attempt even when it finished, before or during the wait, and reviews its commits no further. Run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`; it kills a recorded live run. If that cleanup exits neither 0 nor 4, stop and ask the operator under condition 1. Quote its exit code and stderr to the operator. If it exits 4, follow handling-reports.md: write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` stderr lines, when it has any. Then carry on. If `git -C <worktree> status --porcelain` lists edits, run `git -C <worktree> stash push -u -m 'run-plan lost attempt Task <N>'`. If the stash exits non-zero, stop and ask the operator under condition 1. After a stash, write `Task <N>: lost attempt edits stashed (<stash>)`, with `<stash>` from `git -C <worktree> rev-parse stash@{0}`. Run `git -C <worktree> reset --hard <BASE>`", t)
        self.assertNotIn("clean -fd`. Then run `python3 <abs>/scripts/opencode_implement.py cleanup", t)
        self.assertIn("\n- `OpenCode pid:` and `OpenCode pid ended:` lines are finding records too.\n", t)
        for gone in ("opencode attempt 1 failed", "attempt 2 failed", "attempt <k> fix round", "model mismatch"):
            self.assertNotIn(gone, t)
        finding = t.split("These are finding records")[1]
        self.assertNotIn("opencode attempt", finding)
        self.assertNotIn("fallback to sonnet", finding)
        self.assertIn("no `Task <N>: fallback to sonnet` line, fall back to Sonnet. Run-plan resumes no OpenCode attempt and starts no attempt 2. Its other lines do not change this.", t)
        self.assertNotIn("fall back at once", t)

    def test_resumed_sonnet_fallback_checks_the_worktree(self):
        t = self.read("run-plan/references/resuming.md")
        row = next(l for l in t.splitlines() if l.startswith("   | `Task <N>: fallback to sonnet …` with nothing after it |"))
        self.assertTrue(row.endswith(
            "| Sonnet is next | Run the live-run check below, with the attempt-1 BASE as `<sha>`; skip its last step."
            " If `git -C <worktree> status --porcelain` lists edits, stop and ask the operator under condition 1."
            " If `git -C <worktree> rev-parse HEAD` differs from that BASE, stop and ask the operator under condition 7."
            " Otherwise dispatch Sonnet fresh, at review round 1 |"), row)

    def test_final_review_cleanup_failure_keeps_workspace(self):
        t = self.read("run-plan/references/final-review.md")
        self.assertIn("exits 4", t)
        self.assertIn("python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>", t)

    def test_round_2_attempt_lines_carry_base_and_fix_round(self):
        for rel in ("run-plan/references/fix-loop.md", "run-plan/references/handling-reports.md"):
            t = self.read(rel)
            self.assertIn("opencode attempt <k> started (BASE <sha>)", t, rel)
            self.assertIn("opencode attempt <k> fix round (<X> addressed, <Y> open", t, rel)
        self.assertIn("(BASE <sha>)", self.read("run-plan/SKILL.md"))

    def test_resume_session_and_cleanup_lines_are_finding_records(self):
        t = self.read("run-plan/references/resuming.md")
        self.assertIn("`OpenCode session:` and `OpenCode session deleted:` lines are finding records", t)
        self.assertIn("skipped when finding", t)
        self.assertIn("OpenCode cleanup failed:", t.split("These are finding records")[1])
        self.assertIn("only `fix round <R>/2` and cap lines written after that fallback line", t)

    def test_resume_trigger_needs_an_attempt_line_and_cleanup_failure_follows_handling_reports(self):
        t = self.read("run-plan/references/resuming.md")
        for s in ("has a `Task <N>: opencode attempt 1 started` line", "A task with no attempt line follows the normal rows",
                  "If it exits 4, follow handling-reports.md"):
            self.assertIn(s, t)

    def test_cleanup_exit_7_stops_every_caller(self):
        resuming = self.read("run-plan/references/resuming.md")
        self.assertIn("cleanup --run-dir <workspace>`. If it exits neither 0 nor 4, stop and ask the operator under condition 1.", resuming)
        handling = self.read("run-plan/references/handling-reports.md")
        self.assertIn("on exit 3: run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`, reset, write", handling)
        self.assertIn("- If either cleanup exits neither 0 nor 4, stop and ask the operator under condition 1, before the reset.", handling)
        fix_loop = self.read("run-plan/references/fix-loop.md")
        self.assertIn("- If that cleanup exits neither 0 nor 4, name the exit code and quote its stderr in the cap report.\n"
                      "- If that cleanup exits 4, write", fix_loop)
        final = self.read("run-plan/references/final-review.md")
        self.assertIn("and carry on; on any other non-zero exit, name its exit code and quote its stderr;", final)
        self.assertIn("If cleanup exits neither 0 nor 4, stop and ask the operator under condition 1, naming its exit code and stderr. "
                      "Skip `rm -rf <workspace>` and push nothing.", final)
        self.assertIn("Send the steps 1–3 lists with that question.", final)
        self.assertNotIn("On any other non-zero exit, skip `rm -rf <workspace>`", final)

    def test_attempt_2_cleans_up_before_reset(self):
        handling = self.read("run-plan/references/handling-reports.md")
        self.assertIn("- Attempt 2: run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`, "
                      "reset, write `Task <N>: opencode attempt 2 started (BASE <sha>)`, then a fresh `run` without `--session`.", handling)
        self.assertNotIn("- Attempt 2: reset,", handling)
        self.assertLess(handling.index("- Attempt 2: run"), handling.index("- If either cleanup exits neither 0 nor 4"))
        self.assertIn("If it exits 4, write `OpenCode cleanup failed: <ids>` with the ids of its "
                      "`cannot delete <id>:` stderr lines, when it has any. Then carry on.", handling)
        skill = self.read("run-plan/SKILL.md")
        self.assertIn("A task's attempt 2 and fallback run it with `--task <N>`.", skill)

    def test_cleanup_stops_quote_stderr_so_kept_sessions_reach_the_operator(self):
        resuming = self.read("run-plan/references/resuming.md")
        self.assertIn("If it exits neither 0 nor 4, stop and ask the operator under condition 1. "
                      "Quote its exit code and stderr to the operator.", resuming)
        handling = self.read("run-plan/references/handling-reports.md")
        self.assertIn("stop and ask the operator under condition 1, before the reset. "
                      "Quote its exit code and stderr to the operator.", handling)
        for rel in ("run-plan/references/resuming.md", "run-plan/references/handling-reports.md",
                    "run-plan/references/fix-loop.md", "run-plan/references/final-review.md", "tl-implement/SKILL.md"):
            text = self.read(rel)
            self.assertNotIn("each printed pid", text, rel)
            self.assertNotIn("each pid printed", text, rel)

    def test_plan_end_cleanup_has_the_exit_rules(self):
        skill = self.read("run-plan/SKILL.md")
        line = next(l for l in skill.splitlines() if l.startswith("When a plan ends"))
        self.assertIn("`final-review.md` Finish step 4 and `fix-loop.md` Rules give the exit rules for the finish and the cap.", line)
        self.assertIn("On an operator-ended run's exit 4, write `OpenCode cleanup failed: <ids>` with the ids of its "
                      "`cannot delete <id>:` stderr lines, when it has any. "
                      "Quote cleanup's stderr to the operator. In that run,", line)
        self.assertIn("In that run, on any other non-zero exit, quote its exit code and stderr to the operator.", line)

    def test_resume_cleanup_has_an_exit_4_rule(self):
        resuming = self.read("run-plan/references/resuming.md")
        line = next(l for l in resuming.splitlines() if l.startswith("- On resume, run"))
        self.assertIn("Quote its exit code and stderr to the operator. On exit 4, carry on without a ledger line: "
                      "the next plan-end cleanup or resume retries those sessions.", line)

    def test_exit_4_takes_failed_ids_from_stderr(self):
        clause = ("write `OpenCode cleanup failed: <ids>` with the ids of its "
                  "`cannot delete <id>:` stderr lines, when it has any")
        f = self.read("run-plan/references/final-review.md")
        cap_row = next(l for l in f.splitlines() if l.startswith("| Findings still open"))
        step_4 = next(l for l in f.splitlines() if l.startswith("4. **Cleanup.**"))
        self.assertIn(f"(on exit 4, {clause}, quote cleanup's stderr and carry on;", cap_row)
        self.assertIn(f"If cleanup exits 4, {clause}. Then skip `rm -rf <workspace>`, and carry on.", step_4)
        self.assertIn(f"\n- If that cleanup exits 4, {clause}. Quote cleanup's stderr in the cap report.\n",
                      self.read("run-plan/references/fix-loop.md"))
        self.assertIn(f"If it exits 4, {clause}. Then carry on.",
                      self.read("run-plan/references/handling-reports.md"))
        self.assertIn(f"If it exits 4, follow handling-reports.md: {clause}. Then carry on.",
                      self.read("run-plan/references/resuming.md"))
        self.assertIn(f"On an operator-ended run's exit 4, {clause}.", self.read("run-plan/SKILL.md"))
        for rel in ("run-plan/SKILL.md", "run-plan/references/final-review.md", "run-plan/references/fix-loop.md",
                    "run-plan/references/handling-reports.md", "run-plan/references/resuming.md"):
            self.assertNotIn("<ids from list>", self.read(rel), rel)
        for rel in ("run-plan/SKILL.md", "run-plan/references/final-review.md", "run-plan/references/fix-loop.md",
                    "run-plan/references/handling-reports.md"):
            self.assertNotIn("opencode_implement.py list", self.read(rel), rel)

    def test_plan_end_cleanup_exit_7_writes_failed_lines(self):
        clause = ("write `OpenCode cleanup failed: <ids>` with the ids of its "
                  "`cannot delete <id>:` and `kept <id>:` stderr lines, when it has any")
        final = self.read("run-plan/references/final-review.md")
        cap_row = next(l for l in final.splitlines() if l.startswith("| Findings still open"))
        step_4 = next(l for l in final.splitlines() if l.startswith("4. **Cleanup.**"))
        self.assertIn(f"quote its stderr; on exit 7, also {clause})", cap_row)
        self.assertIn(f"Send the steps 1–3 lists with that question. On exit 7, first {clause}. "
                      "With that question, also send the ids of every `OpenCode cleanup failed:` ledger line, "
                      "each once. Leave out ids with a later `OpenCode session deleted:` line. "
                      "If cleanup exits 4,", step_4)
        self.assertNotIn("Send those lines with that question too.", step_4)
        fix_loop = self.read("run-plan/references/fix-loop.md")
        self.assertIn(f"\n- If that cleanup exits 7, also {clause}.\n", fix_loop)
        self.assertNotIn("Include those", fix_loop)
        skill = self.read("run-plan/SKILL.md")
        line = next(l for l in skill.splitlines() if l.startswith("When a plan ends"))
        self.assertTrue(line.endswith(f"quote its exit code and stderr to the operator. On exit 7, also {clause}. "
                                      "In that run, after any exit, report the ids of every `OpenCode cleanup failed:` ledger line "
                                      "to the operator, each once. Leave out ids with a later `OpenCode session deleted:` line."))

    def test_cleanup_exit_4_quotes_stderr_where_the_run_reports(self):
        final = self.read("run-plan/references/final-review.md")
        step_4 = next(l for l in final.splitlines() if l.startswith("4. **Cleanup.**"))
        self.assertIn("skip `rm -rf <workspace>`, and carry on. Quote cleanup's stderr in the final message. "
                      "Collect every", step_4)
        fix_loop = self.read("run-plan/references/fix-loop.md")
        self.assertIn("stderr lines, when it has any. "
                      "Quote cleanup's stderr in the cap report.\n", fix_loop)
        tl = self.read("tl-implement/SKILL.md")
        line = next(l for l in tl.splitlines() if "Remove the workspace" in l)
        self.assertIn("stderr lines. On exit 4, also quote cleanup's stderr. On an exit other than 4,", line)
        skill = self.read("run-plan/SKILL.md")
        line = next(l for l in skill.splitlines() if l.startswith("When a plan ends"))
        self.assertIn("stderr lines, when it has any. Quote cleanup's stderr to the operator. In that run,", line)

    def test_one_cap_cleanup_and_one_failed_line_form(self):
        final = self.read("run-plan/references/final-review.md")
        cap_row = next(l for l in final.splitlines() if l.startswith("| Findings still open"))
        self.assertIn("The plan stops as at the fix-loop cap in references/fix-loop.md, "
                      "but runs only this row's cleanup.", cap_row)
        self.assertIn("Collect every `OpenCode cleanup failed:` ledger line. "
                      "List each of their ids once in the final message, "
                      "except ids with a later `OpenCode session deleted:` line.", final)
        self.assertIn("and the ids of any `OpenCode cleanup failed:` lines, each once, except ids with a later "
                      "`OpenCode session deleted:` line, to the operator.", cap_row)
        fix_loop = self.read("run-plan/references/fix-loop.md")
        self.assertIn("When a rule writes one cleanup run's failed ids, join them with spaces:\n\n```\n"
                      "OpenCode cleanup failed: <id> <id> …\n```", fix_loop)

    def test_task_cap_reports_every_failed_line(self):
        fix_loop = self.read("run-plan/references/fix-loop.md")
        self.assertIn("to the operator. In the cap report, list the ids of every `OpenCode cleanup failed:` "
                      "ledger line, each once. Leave out ids with a later `OpenCode session deleted:` line. "
                      'Also list "Rulings I made"', fix_loop)
        handling = self.read("run-plan/references/handling-reports.md")
        self.assertIn("Then carry on. Finish, a cap report or an operator-ended run lists those ids.\n", handling)

    def test_finish_collects_cleanup_failed_lines(self):
        f = self.read("run-plan/references/final-review.md")
        self.assertIn("Collect every `OpenCode cleanup failed:` ledger line", f)
        self.assertLess(f.index("First run `python3"), f.index("Collect every `OpenCode cleanup failed:`"))
        self.assertLess(f.index("Collect every `OpenCode cleanup failed:`"), f.index("When cleanup exited 0, run `rm -rf <workspace>`"))
        cap_row = next(l for l in f.splitlines() if l.startswith("| Findings still open"))
        self.assertIn("`OpenCode cleanup failed:` lines", cap_row)

    def test_failed_cleanup_is_logged_and_run_continues(self):
        for rel in ("run-plan/references/handling-reports.md", "run-plan/references/final-review.md"):
            t = self.read(rel)
            self.assertIn("OpenCode cleanup failed: <ids>", t, rel)
        f = self.read("run-plan/references/final-review.md")
        self.assertIn("Finish reports those ids", f)
        cap_row = next(l for l in f.splitlines() if l.startswith("| Findings still open"))
        self.assertIn("OpenCode cleanup failed:", cap_row)

    def test_batching_keeps_one_implementer(self):
        t = self.read("run-plan/references/batching.md")
        for s in ("- A batch holds only tasks marked plain `sonnet` or carrying no mark. A `sonnet — <reason>` task runs alone, because its reason asks for its own review.",
                  "- A task whose mark is `**Implementer:** opencode` never joins a batch. Attempts, ledger lines and fallback count per task, so it runs alone."):
            self.assertIn(s, t)

    def test_a_batch_gets_one_dispatch_with_every_brief(self):
        t = self.read("run-plan/SKILL.md")
        b = self.read("run-plan/references/batching.md")
        for s in ("A new implementer subagent takes each task, or each batch from [references/batching.md](references/batching.md), and one `review-change` round checks it.",
                  "So each task, or each batch, goes to a subagent that starts blank and sees none of this session's history.",
                  "becomes `…/task-N-report.md`. A batch takes the first task's report path, per [references/batching.md](references/batching.md).",
                  "This review gates one task, or one batch. Breadth across the branch waits for the final review.",
                  "| Every task gets its task review | The design-doc lane. A batch gets one review for all its tasks |",
                  "| Task | The same brief file, plus the report file. A batch passes every brief, plus its one report file |",
                  "Write the completion line in the same message as the task's other bookkeeping. A batch writes one per task, each with the same text."):
            self.assertIn(s, t)
        for s in ("2. Run `task-brief` once for each task. Never merge or edit a brief.",
                  "3. Send every brief, in task order, to a single implementer subagent. Its report path comes from the first task's brief. The template's task line names every task, and its brief cell lists every brief path.",
                  "4. Review the combined diff as one unit. Its Task input is every brief plus the one report file. The design-doc lane skips this review.",
                  "- Before dispatch, write `Task <N>: in batch <list> (BASE <sha>)` for each task, with `<list>` naming every task in the batch. You write each later status line once per task, with the same text. Write each `Task <N>: pre-existing:` or `minor (deferred)` line once, with the batch's first task as `<N>`. Write each `Ruling:` line once."):
            self.assertIn(s, b)
        self.assertNotIn("ONE dispatch brief", b)
        self.assertIn("The controller fills this template to dispatch one implementer subagent for one task. For a batch, Task N names every task and [BRIEF_FILE] lists every brief, per [references/batching.md](references/batching.md).", self.read("run-plan/implementer-prompt.md"))

    def test_resume_and_fix_loop_run_a_batch_as_one_unit(self):
        r = self.read("run-plan/references/resuming.md")
        f = self.read("run-plan/references/fix-loop.md")
        for s in ("5. Act on that line per task. A batch acts as one unit, per the `in batch` bullet below:",
                  "- A `Task <N>: in batch <list> (BASE <sha>)` line is no status line. It ties the tasks in `<list>` together: resume them as one unit. Use the most advanced status any of them shows, in this order: none, fix round 1, fix round 2, complete. Copy that line for each task that lacks it, with that task's number. Then act on it once for the batch. A cap line on any of them holds the whole batch."):
            self.assertIn(s, r)
        self.assertIn("A batch from `batching.md` runs one fix loop for all its tasks. Its rounds, cap and escalation count once for the batch. Any fresh fixer, escalated or not, takes the whole batch, with every brief and the first task's report file. The batch counts as the one task that `route-subagents` escalates. `batching.md` limits which tasks join a batch at dispatch, not the fixer's model.", f)
        self.assertIn("| Any round, no way to message the live subagent | A fresh implementer with the brief path, the report-file path and the findings. Its model is the one the rows above give that round. The report file serves as its persistent memory. |", f)

    def test_an_unbuilt_batch_is_dispatched_again(self):
        r = self.read("run-plan/references/resuming.md")
        self.assertIn("   | None, though the task has other lines | Review round 1 done at most | Resume at that review. A batch or a `dispatched` task with no report file goes back to dispatch, per the bullets below |", r)
        self.assertIn("- A batch at status none with no report file at its first task's report path has no reply from its implementer. Dispatch it again per `batching.md`. Its BASE is the sha on its `in batch` line, not the current HEAD. Keep every commit after that sha. Tell the new implementer which commits `git -C <worktree> log --oneline <sha>..HEAD` lists. Put that list in the template's Context cell. When `git -C <worktree> status --porcelain` lists edits, tell it they come from the lost run. Its implementer reported nothing, so this is no retry. Keep its `in batch` lines and write no new ones. With the report file present, run the live-run check below. Then, when `git -C <worktree> status --porcelain` lists edits, rename the report file to `<report path>.lost` and follow this bullet as with no report file. Otherwise run `python3 <abs>/scripts/opencode_implement.py status --report <report path>`. It prints the report's status token, parsed by the rule `run` applies to an OpenCode reply. Handle that token as the lost reply under Step 2 of `SKILL.md`, with BASE `<sha>`. This wins over this file's step 5 row `Resume at that review`. When it exits 1, no status line in the report counts, so resume at review round 1 over `<sha>..HEAD`. Exit 6 means it could not read the report, so no status in it counts. Then rename the report file to `<report path>.lost` and follow this bullet as with no report file. Exit 2 means a relative, missing or directory path: fix the path and run it again.", r)
        self.assertNotIn("| Review round 1 done at most | Resume at that review |", r)

    def test_a_redispatch_waits_for_a_quiet_worktree_and_settles_lost_edits(self):
        r = self.read("run-plan/references/resuming.md")
        self.assertIn("- Before either dispatch, check for a live lost run. When the platform lists the lost run as a running task, wait for it under Waiting on subagents in `SKILL.md`. Its finish notice means it stopped: skip the timestamp checks and go to this bullet's last step. `find <worktree> -path '*/.git' -prune -o -type f -mmin -10 -print | git -C <worktree> check-ignore --stdin -n -v | grep '^::'` lists recent edits to files git does not ignore. `git -C <worktree> log --since='10 minutes ago' --oneline <sha>..HEAD` lists the lost run's recent commits. Any output means its implementer is still running. After output, wait one stretch under Waiting on subagents in `SKILL.md`, then check again, three checks at most. No output means it counts as stopped, so the Task loop's running-implementer row does not apply. Output on the third check is a stop under condition 1, even in a file a brief names; the next bullet covers only a stopped run. Dispatch nothing and ask the operator: a second implementer would overwrite live work. Once both print nothing, look for the report file again.", r)
        self.assertNotIn("-type f -mmin -10 -print` lists recent edits.", r)
        self.assertIn("Nobody waits on a human while a plan runs, except at the stops above, which outrank this section. Conflicts, ambiguities and plan defects each get a ruling from you.", self.read("run-plan/SKILL.md"))
        self.assertIn("- Tell the new implementer to keep each uncommitted lost-run edit its briefs ask for. Tell it to revert every other edit in a file its briefs name. Tell it to list both kinds in its report. Name each edit by file; its values stay in the briefs. For those edits, this wins over the template's Files table and is no stop under condition 1. An edit in a file no brief names is a stop under condition 1: ask the operator before that dispatch. Handle its reply under Step 2 of `SKILL.md`; the lost run counts as no failure or retry.", r)

    def test_a_lost_single_task_is_dispatched_again(self):
        r = self.read("run-plan/references/resuming.md")
        bullet = "- A `Task <N>: dispatched (BASE <sha>)` line is no status line. A task at status none with that line and no report file at its report path has no reply from its implementer. Dispatch it again alone, under Step 1 of `SKILL.md`. Its BASE is the sha on its `dispatched` line, not the current HEAD. Keep every commit after that sha. Tell the new implementer about those commits and the lost run's edits, as the bullet above says for a batch. Keep its `dispatched` line and write no new one. With the report file present, run the live-run check below. Then, when `git -C <worktree> status --porcelain` lists edits, rename the report file to `<report path>.lost` and follow this bullet as with no report file. Otherwise run `python3 <abs>/scripts/opencode_implement.py status --report <report path>`. It prints the report's status token, parsed by the rule `run` applies to an OpenCode reply. Handle that token as the lost reply under Step 2 of `SKILL.md`, with BASE `<sha>`. This wins over this file's step 5 row `Resume at that review`. When it exits 1, no status line in the report counts, so resume at review round 1 over `<sha>..HEAD`. Exit 6 means it could not read the report, so no status in it counts. Then rename the report file to `<report path>.lost` and follow this bullet as with no report file. Exit 2 means a relative, missing or directory path: fix the path and run it again. In the next two bullets, its brief counts as the briefs."
        self.assertIn(bullet, r)
        self.assertLess(r.index("- A batch at status none"), r.index(bullet))
        self.assertLess(r.index(bullet), r.index("- Before either dispatch, check for a live lost run."))
        self.assertNotIn("- Before that dispatch, check for a live lost run.", r)
        self.assertNotIn("With the report file present, resume at review round 1", r)
        self.assertNotIn("read the report's status", r)
        self.assertNotIn("then resume at review round 1", r)
        self.assertNotIn("Otherwise resume at review round 1", r)
        self.assertNotIn("A line naming more than one token counts as none.", r)
        self.assertIn('sub.add_parser("status")', (SKILLS / "run-plan/scripts/opencode_implement.py").read_text())
        self.assertIn("- **BASE.** Capture `git -C <worktree> rev-parse HEAD` just before dispatching. The review package, every fix-round diff and round 1's range base depend on it. Before a task's `Agent` dispatch outside a batch, write `Task <N>: dispatched (BASE <sha>)` to the ledger, with that sha. Skip it when the task already has a `dispatched` or `opencode attempt` line.", self.read("run-plan/SKILL.md"))


class PlanMarkingTest(unittest.TestCase):
    def test_template_carries_the_implementer_line_after_interfaces(self):
        t = (SKILLS / "write-plan/SKILL.md").read_text()
        self.assertLess(t.index("**Interfaces:**", t.index("### Task N:")), t.index("**Implementer:**"))
        section = t[t.index("### Implementer line"):t.index("## Step content")]
        for rule in ("| Listed: in `implementers.opencode.repos` and in the plan's `affects:` | `**Implementer:** opencode` |",
                     "| Any other, or no `implementers.opencode` in the workspace config | `**Implementer:** sonnet`, no reason needed |",
                     "code and knowledge alike",
                     "`**Implementer:** sonnet — <reason>`",
                     "| `sensitive` |", "| `workflow` |", "| `coupled` |", "| `open test` |", "| `command` |",
                     "no command it can run proves the same assertions", "The task must edit a file OpenCode denies",
                     "No other reason counts", "a knowledge task in a listed repo is always `opencode`",
                     "An order, price or ERP field is not payment code.",
                     "or are a schema or data migration", "A field edit inside an existing transaction does not count.",
                     "A call-site edit does not count as a use case.",
                     "A step for the operator or the controller is not a task",
                     "A schema migration is its own task, before the slice that uses it.",
                     "one use case, or one function or script behaviour",
                     "in whatever module it sits",
                     "Pages that must change together share one task.",
                     "A task that also changes code or tests is a code task",
                     "A design-document task carries no `**Implementer:**` line.",
                     "A task without the line runs on Sonnet."):
            self.assertIn(rule, section)
        for gone in ("the task stays `sonnet`", "No later task in another module consumes",
                     "Mark `opencode` only when", "at most 3 files"):
            self.assertNotIn(gone, t)

    def test_route_subagents_has_opencode_row_gate_check_and_scoped_tier_rule(self):
        t = (SKILLS / "route-subagents/SKILL.md").read_text()
        self.assertIn("| OpenCode implementer |", t)
        self.assertIn("two OpenCode attempts", t)
        gate = t[t.index("## Plan gate"):t.index("## Implementer readiness")]
        self.assertIn("**Implementer:** opencode", gate)
        self.assertIn("Claude `model:`", t[t.index("## Model parameter"):t.index("## Design-doc lane")])
        for rule in ("The gate checks every `**Implementer:**` mark both ways",
                     "An `**Implementer:**` line on a design-document task.", "on a code task where a reason holds",
                     "`sonnet` on a knowledge task", "with no reason", "missing from the plan's `affects:`", "A missing line", "`sonnet — <reason>`",
                     "when a table reason holds for a code task, else `**Implementer:** opencode`.",
                     "outside a listed repo"):
            self.assertIn(rule, gate)
        self.assertNotIn("four rules", gate)
        roles = t[t.index("## Roles in the code lane"):t.index("## Model parameter")]
        self.assertLess(roles.index("| OpenCode implementer |"), roles.index("| Sonnet implementer |"))
        self.assertIn("Default in a listed repo", roles)
        lane = t[t.index("## Knowledge lane"):t.index("## Plan gate")]
        self.assertIn("Pages that must change together share one task", lane)
        self.assertIn("A task that also changes code or tests takes the code lane.", lane)
        exceptions = t[t.index("## Exceptions"):]
        for rule in ("Each case below overrides the sections above.",
                     "The plan gate reports no finding on a mark the operator chose.",
                     "does not mention the gate, so it is no skip.", "no plan holds it"):
            self.assertIn(rule, exceptions)
        self.assertIn("every fact sheet, in full, in the `--context-file`", lane)
        run_plan = (SKILLS / "run-plan/SKILL.md").read_text()
        self.assertIn("The task's `**Implementer:**` mark picks the implementer", run_plan)
        self.assertNotIn("`sonnet` for code", run_plan)

    def test_sonnet_row_allows_one_batch(self):
        t = (SKILLS / "route-subagents/SKILL.md").read_text()
        roles = t[t.index("## Roles in the code lane"):t.index("## Model parameter")]
        self.assertIn("| Sonnet implementer | `model: sonnet`, `effort: medium` | One task marked `sonnet` or without a mark per subagent, or one batch of plain-`sonnet` or unmarked tasks per `batching.md` in `run-plan` |", roles)
        self.assertNotIn("one task per subagent", roles)

    def test_tl_implement_follows_the_mark_and_checks_it_in_its_gate(self):
        t = (SKILLS / "tl-implement/SKILL.md").read_text()
        self.assertIn("| implementer | Per the task's `**Implementer:**` mark; Sonnet in step 6 |", t)
        self.assertIn("| implementer | Per the task's `**Implementer:**` mark; Sonnet in step 6 | One plan task per subagent, or one batch of plain `sonnet` or unmarked tasks per `batching.md` in `run-plan`, test first | Decides a key-class item |", t)
        self.assertIn("| 4 | Build | `run-plan`: one implementer per task or per `batching.md` batch, per its mark, `test-first`, per-task or per-batch and final `review-change` | Commits on the branch, ledger | — |", t)
        self.assertNotIn("Sonnet implementers", t)
        gate = t[t.index("### Step 3, plan gate"):t.index("### Step 4, build")]
        self.assertIn("It checks every `**Implementer:**` mark both ways, per the plan gate in `route-subagents`.", gate)


class ConfigDocsTest(unittest.TestCase):
    def test_config_md_documents_keys_and_console_settings(self):
        t = (SKILLS / "using-tl-relay/config.md").read_text()
        for s in ("implementers.opencode.model", "implementers.opencode.repos",
                  "Allow free endpoints that train on request data",
                  "Allow paid endpoints that train on request data", "OpenCode v2"):
            self.assertIn(s, t)

    def test_example_yaml_has_commented_block(self):
        t = (SKILLS.parent / "config.example.yaml").read_text()
        self.assertIn("# implementers:", t)
        self.assertIn("opencode-go/deepseek-v4.1-flash#high", t)

    def test_tl_implement_cleans_up_where_the_workspace_is_removed(self):
        t = (SKILLS / "tl-implement/SKILL.md").read_text()
        line = next((l for l in t.splitlines() if "Remove the workspace" in l), "")
        self.assertIn("<skill dir>/../run-plan/scripts/opencode_implement.py cleanup", line)
        self.assertNotIn("<abs>", line)
        self.assertNotIn("opencode_implement.py list", line)
        self.assertIn("On any non-zero exit, skip the delete and report the ids of cleanup's "
                      "`cannot delete <id>:` and `kept <id>:` stderr lines. On exit 4,", line)
        self.assertIn("On an exit other than 4, also stop, report the exit code and quote cleanup's stderr.", line)

    def test_config_md_states_model_required_and_empty_repos(self):
        t = (SKILLS / "using-tl-relay/config.md").read_text()
        self.assertIn("An empty `repos` sends every task to Sonnet", t)
        self.assertIn("`model` is required", t)

    def test_readme_lists_the_opencode_keys(self):
        t = (SKILLS.parent / "README.md").read_text()
        table = t[t.index("| Key | Default | Effect | Read by |"):t.index("- A relative path resolves against the workspace root.")]
        for row in ("| `implementers.opencode.model` | unset: every task runs on Sonnet | The OpenCode model, as `provider/model#variant`. Required once the `implementers.opencode` block exists | `route-subagents`, `run-plan` |",
                    "| `implementers.opencode.repos` | empty: every task runs on Sonnet | Repo names, matched exactly on the last segment of the `origin` URL, with `.git` stripped. A repo in this list and in the plan's `affects:` defaults to OpenCode | `write-plan`, `route-subagents`, `run-plan` |"):
            self.assertIn(row, table)


class FixLoopCleanupTest(unittest.TestCase):
    def test_cap_cleanup_failure_is_logged_and_reported(self):
        t = (SKILLS / "run-plan/references/fix-loop.md").read_text()
        cap = t.split("Before reporting at the cap")[1].split("## Ledger lines")[0]
        self.assertIn("exits 4", cap)
        self.assertIn("`OpenCode cleanup failed: <ids>`", cap)
        self.assertIn("list the ids of every `OpenCode cleanup failed:` ledger line", cap)


class RunDirWordingTest(unittest.TestCase):
    def test_docs_do_not_claim_nothing_else_is_reachable(self):
        for rel in ("run-plan/SKILL.md", "run-plan/opencode-prompt.md"):
            t = (SKILLS / rel).read_text()
            self.assertNotIn("nothing else reaches it", t, rel)
        src = (SKILLS / "run-plan/scripts/opencode_implement.py").read_text()
        self.assertNotIn("are reachable", src)
        for rel in ("run-plan/SKILL.md", "run-plan/opencode-prompt.md", "run-plan/scripts/opencode_implement.py"):
            self.assertIn("the read rules allow only the brief and the report, and the edit rules allow only the report",
                          (SKILLS / rel).read_text(), rel)


class PlanHtmlDocsTest(unittest.TestCase):
    def test_write_plan_renders_the_html_companion(self):
        t = (SKILLS / "write-plan/SKILL.md").read_text()
        save = t[t.index("## Save and hand-off"):]
        nxt = save.find("\n## ", 3)
        if nxt != -1:
            save = save[:nxt]
        for needle in ("scripts/plan_html.py", "--list-prose", "`<skill dir>`",
                       "`.md` replaced by `.extras.json`", "`.md` replaced by `.html`",
                       '"translations"', '"lang"', '"flow"', "workspace config",
                       "When it exits non-zero", "operator_language", "translate the new hashes",
                       "Render it again on every revision pass.", "`en-*`", "`pt-BR`",
                       '{"flow": [{"en": "Parse"}, {"en": "Render"}, {"en": "Publish"}]}', "(page: `<html path>`)",
                       "return the saved plan path to the caller",
                       ):
            self.assertIn(needle, save)

    def test_a_render_warning_is_checked_before_the_hand_off(self):
        t = (SKILLS / "write-plan/SKILL.md").read_text()
        save = t[t.index("## Save and hand-off"):]
        start, end = save.index("**Render warning.**"), save.index("Publish the page as an Artifact")
        self.assertLess(save.index("Render with `python3"), start)
        self.assertLess(start, end)
        rule = " ".join(save[start:end].split())
        for needle in ("exits 0", "`plan_html: task <N>: task-brief: warning:`",
                       "run-plan/scripts/task-brief <saved path> <N> <scratch file>",
                       "end at the section's last line and hold nothing after it",
                       "one `step-title` entry for each section step, and no other",
                       "When both checks hold, leave the plan as it is.",
                       "even when a caller gates it", "only the markers of each wrong fence",
                       "Keep every content line inside its block.",
                       "A mismatch or a non-zero exit after a repair is a failed repair.",
                       "The repair starts no second self-review.",
                       "After a second failed repair of one task",
                       "only when every checked task matches", "Never edit the page by hand.",
                       ):
            self.assertIn(needle, rule)
