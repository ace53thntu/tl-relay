import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


class PlanHandoffTest(unittest.TestCase):
    def test_write_plan_returns_the_plan_to_a_gating_caller(self):
        text = (ROOT / "skills/write-plan/SKILL.md").read_text()
        self.assertIn("Implementation waits until they approve it.", text)
        self.assertIn("Once the human approves: **REQUIRED SUB-SKILL:** `run-plan`.", text)
        self.assertIn("the caller gates the plan itself", text)
        self.assertIn("return the saved plan path to the caller", text)
        self.assertIn("The caller decides when `run-plan` starts.", text)
        self.assertNotIn("verdict file", text)
        self.assertNotIn("have reviewed it", text)
        self.assertLess(text.index("the caller gates the plan itself"), text.index("Otherwise, hand off after saving and self-review"))
        self.assertLess(text.index("Otherwise, hand off after saving and self-review"), text.index("Once the human approves: **REQUIRED SUB-SKILL:**"))

    def test_run_plan_ruling_may_carry_a_key_class(self):
        text = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("Ruling: <what you decided> — <why> — <what it costs if wrong>", text)
        self.assertIn("Ruling: [<key_class>] <what you decided>", text)
        self.assertIn("Every ruling starts with `Ruling:`", text)

    def test_run_plan_skips_its_gate_on_a_caller_note_or_its_own_marker(self):
        text = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("When the ledger header holds `Plan gate passed by caller: <path>`", text)
        self.assertIn("When the header holds `Own plan gate: ran`, skip the gate; it already ran.", text)
        self.assertIn("Otherwise run the gate the routing section prescribes", text)
        self.assertIn("Whoever revises a plan after its gate removes `Own plan gate: ran` before resume.", text)
        self.assertIn("Ruling: plan gate skipped — caller gate record <path>", text)
        self.assertLess(text.index("When the ledger header holds `Plan gate passed by caller"),
                        text.index("When the header holds `Own plan gate: ran`"))
        self.assertLess(text.index("When the header holds `Own plan gate: ran`"),
                        text.index("Otherwise run the gate the routing section prescribes"))

    def test_final_review_keeps_the_workspace_on_the_caller_note(self):
        text = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        self.assertIn("rm -rf <workspace>", text)
        self.assertIn("When the ledger header holds `Keep workspace`, skip the delete.", text)
        self.assertIn("skip the delete. Find that note per Setup step 5 of `SKILL.md`. The caller reads", text)
        self.assertIn("The caller reads the ledger there and removes the workspace.", text)

    def test_resume_adds_missing_caller_notes(self):
        text = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        self.assertIn("add each caller note the ledger header lacks", text)
        self.assertIn("only when the ledger records no plan gate of its own", text)

    def test_run_plan_defines_the_header_and_records_its_own_gate(self):
        text = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("Header notes start at line 2.", text)
        self.assertIn("The first blank line ends the header; with no notes, line 2 is that blank line.", text)
        self.assertIn("Write each caller note there. Find each header note later by its prefix,"
                      " after skipping leading `#`, `-`, `*` or `>` marks and spaces.\n", text)
        self.assertIn("then write `Own plan gate: ran` in the ledger header.", text)

    def test_resume_keeps_the_gate_and_keep_workspace_notes_current(self):
        text = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        self.assertIn("inserting it in the header and never at the end", text)
        self.assertIn("the header lacks `Own plan gate: ran`", text)
        self.assertIn("A note already present keeps its value, except `Keep workspace`.", text)
        self.assertIn("add it when passed, remove it when not.", text)

    def test_final_review_scopes_the_history_record_and_keeps_tags(self):
        text = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        self.assertIn("5. After the delete, git history holds the record.", text)
        self.assertIn("the kept ledger holds it until the caller removes it.", text)
        self.assertIn("A ruling keeps its `[<key_class>]` tag.", text)

    def test_run_plan_names_the_five_key_classes(self):
        import re
        text = (ROOT / "skills/run-plan/SKILL.md").read_text()
        line = re.search(r"five key classes \(([^)]*)\)", text).group(1)
        self.assertEqual(tuple(re.findall(r"`(\w+)`", line)), ("contract", "data_model", "architecture", "security_release", "timeline"))


    def test_final_review_skips_a_one_task_plan_its_task_review_covered(self):
        text = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        for s in ("- the plan has exactly one task;",
                  "- that task's review ran one round, with no fix round, no second OpenCode attempt and no fallback to Sonnet;",
                  "- that round's range base is the branch's merge base, computed as in step 1, and its head is the current `HEAD`.",
                  "and the task has no `fix round`, `opencode attempt 2 started` or `fallback to sonnet` line.",
                  "If you rule that a `minor (deferred)` line must be fixed before merge, do not skip: run step 1 onward.",
                  "Final: skipped — task review covered <base7>..<head7>",
                  'list each `minor (deferred)` line under "Deferred minors"',
                  "or it was skipped, by the design-doc lane or by the one-task skip."):
            self.assertIn(s, text)
        self.assertLess(text.index("**Skip.**"), text.index("1. **Range.**"))
        self.assertLess(text.index("write one `Ruling:` line per minor"), text.index("then write `Final: skipped"))

    def test_a_skipped_final_review_is_done_and_its_minors_triaged(self):
        resuming = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        self.assertIn("  Final: skipped — …\n", resuming)
        self.assertIn("- A `Final: skipped` line proves the final review is done. No fix wave starts.", resuming)
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("When final-review.md's one-task skip applies, you triage it instead, with one `Ruling:` line per minor.", fix_loop)
        skill = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("unless a one-task plan's single task-review round already covered it", skill)
        self.assertIn("| The final review runs first, unless final-review.md's one-task skip applies |", skill)
        self.assertIn("branch-wide review or its one-task skip, one fix wave at most, then the finish", skill)

    def test_a_one_task_plans_task_review_reads_the_spec_and_the_plan(self):
        skill = (ROOT / "skills/run-plan/SKILL.md").read_text()
        row = ("| Spec and plan | One-task plan only: the path of the spec the plan names, marked binding,"
               " and the plan path. With no reachable spec, the plan path alone |")
        self.assertIn(row, skill)
        self.assertLess(skill.index("| Prior findings |"), skill.index(row))
        self.assertLess(skill.index(row), skill.index("The reviewer reads the global-constraints block most closely."))
        scope = "In a one-task plan, also tell the reviewer: a spec requirement nothing implements is a `scope` finding."
        self.assertIn("and a requirement nothing implements. " + scope, skill)
        final = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        relies = "The skip relies on that task review: SKILL.md Step 3 gave it the plan and any reachable spec."
        self.assertIn(relies, final)
        self.assertLess(final.index("The ledger proves the last two"), final.index(relies))
        self.assertLess(final.index(relies), final.index("Triage each `minor (deferred)` line yourself."))
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("with the inputs from its Inputs section. In a one-task plan, also pass the spec and plan from SKILL.md Step 3.", fix_loop)

    def test_review_change_takes_the_spec_and_the_plan_from_its_caller(self):
        review = (ROOT / "skills/review-change/SKILL.md").read_text()
        row = ("| Spec and plan | Optional. The absolute path of the spec, marked binding, and of the plan."
               " With no spec, the plan's absolute path alone. | The caller, where its own rules say to pass them. |")
        self.assertIn(row, review)
        self.assertLess(review.index("| Binding constraints |"), review.index(row))
        self.assertLess(review.index(row), review.index("| Findings already reported |"))
        order = "   - when the inputs hold a spec, an instruction to report an unmet spec requirement as a `scope` finding;"
        self.assertIn(order, review)
        self.assertLess(review.index("a task requirement with no matching change"), review.index(order))
        self.assertLess(review.index(order), review.index("   - the full text of [core.md]"))
        final = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        self.assertIn("it decides which need fixing before merge. Pass the spec and plan through its"
                      " `Spec and plan` input, or the plan alone when no spec was reachable.", final)
        self.assertIn("run exactly one more `review-change` round over the fix range,"
                      " with the same spec and plan.", final)

    def test_cannot_verify_says_the_reviewer_saw_one_tasks_inputs(self):
        text = (ROOT / "skills/run-plan/references/cannot-verify.md").read_text()
        self.assertIn("- The reviewer saw one task's inputs. You hold every task and the run's ledger,"
                      " so the call is yours.\n", text)
        self.assertNotIn("The reviewer saw only the diff", text)

    def test_the_final_review_settles_its_cannot_verify_items(self):
        text = (ROOT / "skills/run-plan/references/cannot-verify.md").read_text()
        lines = [
            'Read this when `review-change` returns "Cannot verify from diff" items,'
            " in a run-plan task review or in the final review.\n",
            "1. Read each item as a requirement the diff cannot show. It sits in unchanged code"
            " or, in a task review, spans tasks.\n",
            "3. Confirmed gap: record it as a `scope` finding. In a task review, the fix loop takes it."
            " In the final review's first round, the fix wave takes it."
            " After the final re-review, it stays open under final-review.md's cap row.\n",
            "4. Write one `Ruling:` line per item, then return to the step that sent you here.\n",
            "- The final reviewer saw the whole branch, but not the ledger. The call stays yours.\n",
        ]
        for line in lines:
            self.assertIn(line, text)
        self.assertLess(text.index("- The reviewer saw one task's inputs."), text.index(lines[4]))
        self.assertNotIn("Mark the task complete only after you settle every item.", text)
        final = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        self.assertIn('These stay out of the fix wave. Settle each "Cannot verify from diff" item per'
                      " [cannot-verify.md](cannot-verify.md), in this round and in the re-review.\n", final)

    def test_both_cap_stops_report_the_rulings(self):
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("- After the cap line, report the open findings and every `pre-existing:` ledger line"
                      " to the operator. In the cap report, list the ids of every `OpenCode cleanup failed:`"
                      " ledger line, each once. Leave out ids with a later `OpenCode session deleted:` line."
                      ' Also list "Rulings I made", per Finish steps 1–2 of final-review.md.'
                      " Then wait.\n", fix_loop)
        final = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        cap_row = next(l for l in final.splitlines() if l.startswith("| Findings still open"))
        self.assertTrue(cap_row.endswith(
            "report the findings, every `pre-existing:` ledger line and the ids of any `OpenCode cleanup failed:` lines,"
            " each once, except ids with a later `OpenCode session deleted:` line,"
            ' to the operator. Also list "Rulings I made", per Finish steps 1–2. Then wait. |'))
        resuming = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        self.assertIn("Y above 0 after round 2: write the cap line, then report and wait as fix-loop.md's Rules say.", resuming)
        self.assertIn("Y above 0 after round 1: run the live-run check, with the line's `<b7>` as `<sha>`, skipping its last step. If `git -C <worktree> status --porcelain` lists edits, stop and ask the operator under condition 1. If `git -C <worktree> merge-base --is-ancestor <b7> HEAD` exits non-zero, stop and ask the operator under condition 7. If `git -C <worktree> rev-list --merges <b7>..HEAD` prints a commit, stop and ask the operator under condition 7. If `git -C <worktree> log --oneline <b7>..HEAD` lists commits, first read the report file's last `## Fix round` section. In a batch, read the first task's report file. Stop and ask the operator under condition 7 if no such section exists or its heading is not `## Fix round 2`. Stop the same way unless it holds fix-loop.md step 8's evidence and ends with a `**Status:** DONE` line. If both hold, run round 2's closing review over `<b7>..HEAD`. Follow fix-loop.md steps 9 to 12, with the line's findings as findings already reported. For step 12's Y, the line's one-liners stand in for step 3's fix message. Leave out any one-liner that a later dismissal ruling names. After `Ruling:` and any `[<key_class>]` tag, that ruling starts with `Task <N> dismissed:`. In a batch, the ruling's `<N>` is the batch's first task. Then act on the new `fix round 2/2` line per this row. With no commits, stop and ask the operator under condition 7 if a `Task <N>: fix round 2 dispatched` line follows the round 1 line. In a batch, any task's marker counts if it follows the batch's earliest round 1 line. Without one, start fix round 2.", resuming)
        self.assertNotIn("write the cap line, report to the operator and wait", resuming)

    def test_fix_round_2_leaves_a_marker_a_resume_reads(self):
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("3. **Send the fix message.** Before any round 2 fixer starts or resumes, fresh or escalated included, write"
                      " `Task <N>: fix round 2 dispatched (FIX_BASE <b7>)`."
                      " `<b7>` comes from round 1's `fix round 1/2` line."
                      " A batch writes the marker for each of its tasks."
                      " Then draft the message. Everything left goes in it, plus the instance rule:", fix_loop)
        self.assertIn("leaves them unfixed. The message names its fix round, 1 or 2, and asks for a matching `## Fix round <R>` heading. Send it once steps 4 to 6 have added their parts.\n4. **Name tests.**", fix_loop)
        self.assertNotIn("Then send the message.", fix_loop)
        self.assertIn("Before any round 2 fixer starts or resumes, write:\n\n```\nTask <N>: fix round 2 dispatched (FIX_BASE <b7>)\n```\n\n"
                      "After each fix round R, write:\n", fix_loop)
        resuming = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        records = resuming.split("These are finding records")[1].split("```")[1]
        self.assertIn("  OpenCode cleanup failed:\n  fix round 2 dispatched\n", records)

    def test_fix_reports_carry_a_round_heading(self):
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("7. **Collect the fix.** Expect the fix report in the same report file,"
                      " appended once the covering tests have run again. It starts with a `## Fix round <R>` heading."
                      " Its reply follows the short contract.", fix_loop)
        self.assertIn("the script prefixes the message itself. The controller writes round 1 into the findings file. Log the fix round", fix_loop)
        self.assertIn("The one-liners name each Y finding, with `(new)` on those first raised this round.", fix_loop)

    def test_fix_loop_dismissals_name_their_task(self):
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("Push back on a wrong one with your reasoning, and log the decision."
                      " Log a dismissal from step 1, or from step 2's plan ruling, as"
                      " `Ruling: Task <N> dismissed: <one-liner> — <why> — <cost>`."
                      " A key-class tag goes before `Task`."
                      " `<one-liner>` copies the finding's one-liner from its `fix round` line word for word, if one exists."
                      " A batch uses its first task's `<N>`.\n", fix_loop)

    def test_the_final_review_leaves_status_lines_a_resume_reads(self):
        final = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        self.assertIn("6. **Fix wave.** If any finding not flagged `pre-existing` remains, write"
                      " `Final: fix wave (FIX_BASE <sha7>, <K> findings) — <finding one-liners>`. Then dispatch ONE fix subagent."
                      " It gets the complete findings list. With none, write `Final: complete (<base7>..<head7>)`"
                      " and go to Finish.\n", final)
        self.assertIn("| Nothing open except `pre-existing` | Write `Final: complete (<base7>..<head7>)`,"
                      " then go to Finish |\n", final)
        cap_row = next(l for l in final.splitlines() if l.startswith("| Findings still open"))
        self.assertIn("The plan stops as at the fix-loop cap in references/fix-loop.md, but runs only this row's cleanup."
                      " Write `Final: stopped at the cap — <finding one-liners>`. Run `python3", cap_row)
        self.assertTrue(cap_row.endswith("per Finish steps 1–2. Then wait. |"))
        self.assertTrue(final.endswith(
            "```\n\nThe fix wave, a finished final review and its cap write these formats:\n\n```\n"
            "Final: fix wave (FIX_BASE <sha7>, <K> findings) — <finding one-liners>\n"
            "Final: complete (<base7>..<head7>)\n"
            "Final: stopped at the cap — <finding one-liners>\n```\n\n"
            "`FIX_BASE` is the head round 1 saw. `<K>` counts the findings sent to the fixer, and the one-liners name them."
            " The complete range runs from the merge base to the head the last round saw.\n"))
        resuming = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        rows = [
            "7. With every task complete, act on the latest `Final:` status line:\n",
            "   | `Final: complete …` or `Final: skipped …` | Go to Finish |\n",
            "   | `Final: stopped at the cap …` | Start nothing and write no cap line. Take the open findings from the cap line."
            " From its cleanup step on, report again as final-review.md's `Findings still open` row says, then wait |\n",
            "   | `Final: fix wave (FIX_BASE <sha>, …) — …` | Start no fix wave."
            " First run the live-run check from the \"Before either dispatch\" bullet below, with `FIX_BASE` as `<sha>`."
            " The fixer counts as the lost run. It has no report file, so skip that bullet's last step."
            " Then stop and ask the operator, under condition 7, in any of these cases."
            " `git -C <worktree> status --porcelain` lists edits."
            " `git -C <worktree> rev-parse HEAD` starts with `FIX_BASE`."
            " `git -C <worktree> merge-base --is-ancestor FIX_BASE HEAD` exits non-zero."
            " `git -C <worktree> rev-list --merges FIX_BASE..HEAD` prints a commit."
            " Otherwise run the re-review over `FIX_BASE..HEAD`,"
            " per final-review.md step 7, with the line's findings as findings already reported |\n",
            "   | None, and no line shows an earlier fix wave | Follow final-review.md from its top |\n",
            "   | None, but a line shows an earlier fix wave | A fix wave may already have run."
            " Stop and ask the operator, under condition 7 |\n",
        ]
        for row in rows:
            self.assertIn(row, resuming)
        self.assertLess(resuming.index("6. With no task waiting at the cap"), resuming.index(rows[0]))
        self.assertLess(resuming.index(rows[0]), resuming.index("- These are finding records."))
        fix_wave = ("- A line shows an earlier fix wave when it starts with `Final`."
                    " Leading `#`, `-`, `*` or `>` marks and spaces do not count."
                    " It is no finding record and holds `fix wave`, `fix-wave` or `fixwave`, ignoring letter case.\n")
        self.assertIn(rows[-1] + "\n" + fix_wave + "\n- These are finding records.", resuming)
        self.assertIn("- A `Final: pre-existing:` line is a finding record and decides nothing."
                      " Step 7's status lines, `Final: skipped` included, decide the final review.\n", resuming)
        self.assertNotIn("proves the final review ran", resuming)

    def test_a_resume_at_a_cap_reports_again(self):
        resuming = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        self.assertIn("   | `Task <N>: stopped at the cap …` | Waiting on the operator's word | Never re-dispatch it."
                      " Take the open findings from the cap line. Run the cap cleanup and report again"
                      " as fix-loop.md's Rules say, then wait |\n",
                      resuming)
        self.assertIn("   | `Final: stopped at the cap …` | Start nothing and write no cap line. Take the open findings from the cap line."
                      " From its cleanup step on, report again as final-review.md's `Findings still open` row says, then wait |\n",
                      resuming)
        self.assertNotIn("resume nothing", resuming.lower())

    def test_the_task_cap_reports_every_pre_existing_line(self):
        fix_loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("report the open findings and every `pre-existing:` ledger line to the operator.", fix_loop)
        self.assertNotIn("the task's `pre-existing:` lines", fix_loop)

    def test_a_capped_review_is_rerun_with_every_finding(self):
        review = (ROOT / "skills/review-change/SKILL.md").read_text()
        self.assertIn("3. The subagent invokes the Skill tool with skill `code-review` and args"
                      " `<effort> <worktree path> range <base>..<head> --max-findings default`. It also reads the diff file.\n",
                      review)
        self.assertIn("   - If the review returned its finding cap, the subagent invokes `code-review` again with args"
                      " `<effort> <worktree path> range <base>..<head> --max-findings all`, waits for it,"
                      " and reports every finding from both runs.\n", review)
        self.assertEqual(review.count("findings may be capped"), 1)

    def test_a_failed_capped_rerun_reruns_the_review_round(self):
        review = (ROOT / "skills/review-change/SKILL.md").read_text()
        rerun = ("   - If the review returned its finding cap, the subagent invokes `code-review` again with args"
                 " `<effort> <worktree path> range <base>..<head> --max-findings all`, waits for it,"
                 " and reports every finding from both runs.\n")
        failed = ("   - If that rerun fails, the subagent reports the first run's findings"
                  " and adds `findings may be capped — rerun failed` to Cannot verify.\n")
        self.assertIn(rerun + failed, review)
        verify = (ROOT / "skills/run-plan/references/cannot-verify.md").read_text()
        rule = ("An item that reports findings may be capped, such as `findings may be capped — rerun failed`,"
                " is no requirement. Build this round's `<key>` first. `<key>` is `Task <N> review of"
                " <base7>..<head7>` or `Final review of <base7>..<head7>`. Use the first seven characters of"
                " each sha in the range this round reviewed. A batch uses its first task's `<N>`. Search the"
                " ledger for a `Ruling:` line whose text, after any `[<key_class>]` tag, starts with this"
                " exact `rerun <key>`. If one exists, stop and ask the operator (run-plan's stop condition 6). Otherwise write"
                " `Ruling: rerun <key> — findings may be capped — <cost>`. Then"
                " run the same review round again with a fresh reviewer and the same inputs. That rerun counts"
                " toward no review cap or per-attempt review count. It adds no fix round or fix wave. Its return"
                " replaces this round's: act on it alone, then return to the step that sent you here. Every"
                " other item follows the steps and bullets below.\n")
        self.assertIn(rule, verify)
        self.assertLess(verify.index(rule), verify.index("1. Read each item as a requirement"))
        self.assertNotIn("review round rerun", verify)
        self.assertNotIn("names the task, any OpenCode attempt and the round", verify)
        self.assertNotIn("If the item comes back", verify)
        self.assertNotIn("If the ledger holds `Ruling: rerun <key>`", verify)
        plan = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("5. A plan so broken that each possible next step is a guess.\n"
                      "6. A review round reports `findings may be capped` while the ledger already holds its exact rerun ruling (references/cannot-verify.md).\n"
                      "7. A resumed fix round or final review whose state neither the ledger nor git settles.\n", plan)
        self.assertIn("| 1, 2, 3, 5, 6 or 7 | Stop and ask the operator |\n", plan)
        self.assertIn("Stops 1, 2, 3, 5, 6 and 7 that wait for the operator and then continue do not clean up.\n", plan)

    def test_round_caps_name_the_capped_rerun(self):
        refs = ROOT / "skills/run-plan/references"
        pairs = [
            (refs / "final-review.md", "with the same spec and plan. A capped rerun under [cannot-verify.md](cannot-verify.md)"
             " replaces that round and is no second re-review.\n"),
            (refs / "fix-loop.md", "each closed by a `review-change` round. A capped rerun under [cannot-verify.md](cannot-verify.md)"
             " replaces its round and counts toward no cap.\n"),
            (refs / "fix-loop.md", "and one closing review. A capped rerun under [cannot-verify.md](cannot-verify.md)"
             " replaces its review and adds none. The fix round runs as"),
            (refs / "handling-reports.md", "and one closing review. A capped rerun under [cannot-verify.md](cannot-verify.md)"
             " replaces its review and adds none. An OpenCode failure is"),
            (ROOT / "skills/review-change/SKILL.md", "6. The review runs at most three rounds. A rerun of a round whose"
             " findings were capped replaces that round and adds none.\n"),
            (ROOT / "skills/review-change/SKILL.md", "| Open findings after round 3 | Stops, reports them to the operator,"
             " and waits. A rerun of a capped round 3 is still round 3. |\n"),
        ]
        for path, text in pairs:
            with self.subTest(path=path.name, text=text[:40]):
                self.assertIn(text, path.read_text())

    def test_review_tables_route_cannot_verify_items(self):
        review = (ROOT / "skills/review-change/SKILL.md").read_text()
        self.assertIn("unclear. |\n| Cannot verify from diff | Follows the caller's own rule for these items when it"
                      " has one. Otherwise checks each item against the code. A confirmed gap becomes a `scope`"
                      " finding, and the other rows apply. Reports an item about capped findings to the operator"
                      " and waits. |\n| Any fix |", review)
        for name in ("run-plan/", "cannot-verify", "fix-loop"):
            self.assertNotIn(name, review)
        loop = (ROOT / "skills/run-plan/references/fix-loop.md").read_text()
        self.assertIn("    | A `pre-existing` finding | The pre-existing route in step 2 |\n"
                      "    | A \"Cannot verify from diff\" item | [cannot-verify.md](cannot-verify.md),"
                      " as in a task review; a confirmed gap joins the open list |\n", loop)

    def test_review_change_names_the_code_review_cap(self):
        review = (ROOT / "skills/review-change/SKILL.md").read_text()
        cap = ("   - At `medium` and `high`, `/code-review` caps a run at 10 findings by default. A `--max-findings default`"
               " run that returns 10 or more has returned its finding cap.\n")
        self.assertIn(cap + "   - If the review returned its finding cap,", review)
        self.assertIn("| Earlier findings | Each one marked ADDRESSED or NOT ADDRESSED, with evidence. |\n"
                      "| Finding counts | The number of findings each `/code-review` run returned, or `no run`. |\n", review)
        self.assertIn("A rerun of a capped round 3 is still round 3. |\n| A first `/code-review` count of 10 or more,"
                      " with no second count | Treats it as an item about capped findings under Cannot verify"
                      " from diff. |\n", review)
        self.assertEqual(review.count("findings may be capped"), 1)

    def test_final_residuals_point_to_the_cannot_verify_rule(self):
        final = (ROOT / "skills/run-plan/references/final-review.md").read_text()
        self.assertIn("10. **Residuals.** Adjudicate what the round reports, and log each decision."
                      " Settle each \"Cannot verify from diff\" item per [cannot-verify.md](cannot-verify.md).\n", final)

    def test_resume_matches_ledger_lines_after_leading_marks(self):
        resuming = (ROOT / "skills/run-plan/references/resuming.md").read_text()
        self.assertIn("  ```\n\n- From step 3 on, match each ledger line after skipping its leading"
                      " `#`, `-`, `*` or `>` marks and spaces.\n"
                      "- `OpenCode session:` and `OpenCode session deleted:` lines are finding records", resuming)

    def test_skill_md_step_citations_land_on_their_steps(self):
        run_plan = ROOT / "skills/run-plan"
        skill = (run_plan / "SKILL.md").read_text()
        setup_steps = {5: "New ledger", 9: "Plan gate"}
        loop_steps = {1: "Dispatch", 2: "Read the status", 3: "Task review", 5: "Complete the task"}
        setup_cited, prefix_cited, suffix_cited = set(), set(), set()
        for doc in [run_plan / "SKILL.md"] + sorted((run_plan / "references").glob("*.md")):
            text = doc.read_text()
            self.assertEqual(re.findall(r"SKILL\.md step \d+", text), [], doc.name)
            setup_cited.update(int(n) for n in re.findall(r"Setup step (\d+)", text))
            prefix_cited.update(int(n) for n in re.findall(r"SKILL\.md Step (\d+)", text))
            suffix_cited.update(int(n) for n in re.findall(r"Step (\d+) of `SKILL\.md`", text))
        self.assertTrue(setup_cited, "no 'Setup step N' citation found")
        self.assertTrue(prefix_cited, "no 'SKILL.md Step N' citation found")
        self.assertTrue(suffix_cited, "no 'Step N of `SKILL.md`' citation found")
        for n in setup_cited:
            self.assertIn(n, setup_steps, f"Setup step {n}")
            self.assertRegex(skill, rf"(?m)^{n}\. \*\*{re.escape(setup_steps[n])}\.\*\*", f"Setup step {n}")
        for n in prefix_cited | suffix_cited:
            self.assertIn(n, loop_steps, f"Step {n}")
            self.assertIn(f"\n### Step {n} — {loop_steps[n]}\n", skill, f"Step {n}")

    def test_design_doc_skip_names_its_task_loop_step(self):
        text = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("| DONE | In the design-doc lane, skip to Step 5 — Complete the task. Otherwise run", text)

    def test_every_ledger_reader_skips_leading_marks(self):
        text = (ROOT / "skills/run-plan/SKILL.md").read_text()
        self.assertIn("Ledger, briefs, reports and review packages all live there.\n"
                      "Every ledger lookup skips leading `#`, `-`, `*` or `>` marks and spaces"
                      " on each line after the ledger's first.\n\nTodos alone vanish", text)
        head = (ROOT / "skills/tl-implement/SKILL.md").read_text()
        self.assertIn("It lists the ledger's `minor (deferred)` and `pre-existing:` lines.\n"
                      "- The head matches each ledger line after skipping its leading"
                      " `#`, `-`, `*` or `>` marks and spaces.\n- `## Test evidence`", head)

class GoalModeTest(unittest.TestCase):
    def read(self, name):
        return (ROOT / "skills" / name).read_text()

    def test_config_keeps_every_gate_by_default_and_names_the_ask_conditions(self):
        text = self.read("using-tl-relay/config.md")
        self.assertIn("Without the block, every gate of every skill stays.", text)
        self.assertIn("| `approve` | `gates` |", text)
        self.assertIn("the operator approved the goal of this work", text)
        for condition in ("1. The choice changes what another team builds or sees.",
                          "2. It changes a release date or a man-day figure.",
                          "3. It reverses an earlier answer of the operator or a fact on a signed page.",
                          "4. No option is clearly better."):
            self.assertIn(condition, text)
        self.assertIn("This setting outranks a lesson that asks the operator at a gate it removes.", text)

    def test_brainstorm_asks_for_one_goal_card(self):
        text = self.read("brainstorm/SKILL.md")
        self.assertIn("With `autonomy.approve: goal` in the workspace config, steps 1 and 3 become one approval, of a goal card.", text)
        self.assertIn("Before it, nothing starts.", text)

    def test_write_plan_skips_the_review_message_in_goal_mode_only(self):
        text = self.read("write-plan/SKILL.md")
        goal = text.index("[goal mode](../using-tl-relay/config.md#autonomy), skip the review message too.")
        self.assertLess(text.index("the caller gates the plan itself"), goal)
        self.assertLess(goal, text.index("Otherwise, hand off after saving and self-review"))
        self.assertIn("Without such a caller, in [goal mode]", text)
        self.assertIn("A goal that nobody approved yet is no goal mode.", text)

    def test_run_plan_publishes_in_goal_mode_and_merges_through_the_gate_only(self):
        skill = self.read("run-plan/SKILL.md")
        self.assertIn("Convention puts each one to the operator first. In [goal mode]", skill)
        self.assertIn("In goal mode, the approved goal card names it instead, or the signed page of the ordered row.", skill)
        final = self.read("run-plan/references/final-review.md")
        self.assertIn("Push and open a PR only on the operator's word. In goal mode, follow", final)
        self.assertIn("The header note `Caller publishes` outranks both", final)
        self.assertIn("python3 -E <abs>/scripts/merge_gate.py merge", final)
        self.assertIn("Never merge in another way, and never change the config, the record or a check to get a pass.", final)

    def test_a_caller_that_publishes_switches_goal_mode_off(self):
        final = self.read("run-plan/references/final-review.md")
        note = "With the header note `Caller publishes`, in goal mode too, do steps 1 to 5 and 8, then return the lists to the caller."
        self.assertIn(note, final)
        self.assertLess(final.index("## Finish"), final.index(note))
        self.assertLess(final.index(note), final.index("In goal mode without that note, do steps 1 to 3"))
        self.assertIn("The header note `Caller publishes` switches this section off.", final)

    def test_a_record_needs_a_review_without_open_findings(self):
        final = self.read("run-plan/references/final-review.md")
        for sentence in ("after a conflict that you resolved, after a commit that you took in,"
                         " and when the gate says that the record covers another change.",
                         "A documents review or a new review counts only when it leaves no open finding except `pre-existing` ones.",
                         "Never write a record for a line that no reviewer read.",
                         "Get a new review per step 2, then do steps 3 to 5 again"):
            self.assertIn(sentence, final)

    def test_a_code_branch_with_open_findings_is_not_published(self):
        final = self.read("run-plan/references/final-review.md")
        self.assertNotIn("With findings still open, do step 4", final)
        self.assertIn("With findings still open after that, write no record and run no gate.", final)
        self.assertIn("When they are on a code branch, push nothing more of any branch and open no pull request."
                      " Stop the whole plan and report the findings, as stop 4 of `SKILL.md` does.", final)
        self.assertIn("When they are on the branch of documents, still do step 4,"
                      " and name each open finding in the body of its pull request.", final)

    def test_the_plan_status_has_one_condition(self):
        final = self.read("run-plan/references/final-review.md")
        self.assertIn("When the plan has no branch of its own, do Finish step 8 in step 6.", final)
        self.assertNotIn("when no branch holds the plan", final)

    def test_a_forced_push_names_the_commit_it_replaces(self):
        final = self.read("run-plan/references/final-review.md")
        self.assertIn("push it with `--force-with-lease=<branch>:<sha>`", final)
        self.assertNotIn("`--force-with-lease`", final)
        self.assertIn("take it in with `git merge --ff-only`", final)

    def test_a_pull_request_body_holds_no_local_path(self):
        self.assertIn("Leave out local paths and private names.", self.read("run-plan/references/final-review.md"))
        self.assertIn("and without local paths or private names.", self.read("tl-implement/SKILL.md"))

    def test_goal_mode_orders_the_finish_of_run_plan(self):
        final = self.read("run-plan/references/final-review.md")
        self.assertIn("In goal mode without that note, do steps 1 to 3, then follow [Goal mode](#goal-mode).", final)
        for sentence in ("After a fix wave, it runs from the base of the final review to the head of the re-review.",
                         "Findings still open there are stop 4 of `SKILL.md`, and you publish nothing.",
                         "wait until every GitHub check that the repository runs on a pull request has started and ended",
                         "the body lists every decision you made without the operator, with the rejected option",
                         "When the last branch has been through these steps, do Finish steps 4 and 5, and step 8 when the plan has no branch of its own."):
            self.assertIn(sentence, final)
        self.assertIn("In goal mode, each `<why>` also names the rejected option", self.read("run-plan/SKILL.md"))

    def test_tl_implement_publishes_a_ready_head_and_still_asks_for_the_comment(self):
        text = self.read("tl-implement/SKILL.md")
        self.assertIn("`Keep workspace` and `Caller publishes`.", text)
        self.assertIn("a `READY` head counts as approved", text)
        self.assertIn("so `## PR body` repeats every decision of the run, tagged or not, with its rejected option", text)
        self.assertIn("migration, auth, payment or Temporal code, the first line of `## PR body` says which.", text)
        self.assertIn("The ticket comment needs its own approval of the shown output, in goal mode too.", text)
        self.assertIn("Publish runs only on an approved `READY` head.", text)


if __name__ == "__main__":
    unittest.main()
