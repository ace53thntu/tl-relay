Read this when a run-plan task review opens the fix loop. Open it again before every round.

| The loop opens on | Notes |
|---|---|
| A `scope` finding | Any severity |
| A Critical or Important finding | Unless flagged `pre-existing` |
| A "Cannot verify from diff" item | Once you confirm it as a real gap |

## Cap

A task gets at most 3 review rounds: review round 1, then up to 2 fix rounds, each closed by a `review-change` round. A capped rerun under [cannot-verify.md](cannot-verify.md) replaces its round and counts toward no cap.
`review-change` sets the same limit.

| Round | Fixer |
|---|---|
| Fix round 1 | The original Sonnet implementer, resumed with its context intact. It gets the open findings verbatim. |
| Fix round 2, default | The same implementer, resumed again |
| Fix round 2, escalated | A fresh implementer on `model: opus`, overriding the template's model. This applies when the review after fix round 1 marks any finding from fix round 1's fix message NOT ADDRESSED. |
| Any round, no way to message the live subagent | A fresh implementer with the brief path, the report-file path and the findings. Its model is the one the rows above give that round. The report file serves as its persistent memory. |

An OpenCode task counts reviews per attempt, from the `Task <N>: opencode attempt <k> started (BASE <sha>)` line (k = 1, 2). Each attempt has one task review, one fix round at most, and one closing review. A capped rerun under [cannot-verify.md](cannot-verify.md) replaces its review and adds none. The fix round runs as `run --session <id> --message-file <findings file>`; the script prefixes the message itself. The controller writes round 1 into the findings file. Log the fix round as `Task <N>: opencode attempt <k> fix round (<X> addressed, <Y> open — <finding one-liners>)`. Any open finding after the closing review, NOT ADDRESSED or new, fails the attempt. An OpenCode task never escalates to Opus.

The cap above applies to an OpenCode task only after its `fallback to sonnet` line. Sonnet then starts at review round 1 with the full cap. The Sonnet rows above are unchanged.

The escalation follows the escalation rule in `route-subagents`: Sonnet has failed the same task twice, so the task moves up.

A batch from `batching.md` runs one fix loop for all its tasks. Its rounds, cap and escalation count once for the batch. Any fresh fixer, escalated or not, takes the whole batch, with every brief and the first task's report file. The batch counts as the one task that `route-subagents` escalates. `batching.md` limits which tasks join a batch at dispatch, not the fixer's model.

## Procedure

1. **Adjudicate.** Weigh every finding, every round. Push back on a wrong one with your reasoning, and log the decision. Log a dismissal from step 1, or from step 2's plan ruling, as `Ruling: Task <N> dismissed: <one-liner> — <why> — <cost>`. A key-class tag goes before `Task`. `<one-liner>` copies the finding's one-liner from its `fix round` line word for word, if one exists. A batch uses its first task's `<N>`.
2. **Divert.** Three kinds of finding skip the loop entirely:
   - **Minor, unless it is `scope`.** Log it on discovery as `Task <N>: minor (deferred): <one-liner>`. Later, the final whole-branch review triages that list before merge. When final-review.md's one-task skip applies, you triage it instead, with one `Ruling:` line per minor. Nobody reads an un-triaged roll-up, which makes it a silent discard.
   - **`plan-mandated`, or in conflict with the plan text.** You rule; the spec outranks the plan text. The ruling enters the ledger before any action.
   - **`pre-existing`.** It keeps its severity and never blocks, Minor or not. Record it once, per SKILL.md Step 5, in the round that first reports it. It gets no `minor (deferred)` line and appears in no fix message.
3. **Send the fix message.** Before any round 2 fixer starts or resumes, fresh or escalated included, write `Task <N>: fix round 2 dispatched (FIX_BASE <b7>)`. `<b7>` comes from round 1's `fix round 1/2` line. A batch writes the marker for each of its tasks. Then draft the message. Everything left goes in it, plus the instance rule: fix every instance of the same pattern within the files the task touches. Outside those files, the fixer lists instances in its report and leaves them unfixed. The message names its fix round, 1 or 2, and asks for a matching `## Fix round <R>` heading. Send it once steps 4 to 6 have added their parts.
4. **Name tests.** The message names each covering test file. For a one-line fix those files are enough.
5. **For an escalated fixer, add three things:** the brief path, the report-file path and the open findings.
6. **Frame the hand-off.** Tell the escalated fixer the task is its own now, after two failed attempts. Point it at the report file for what the earlier implementer tried.
7. **Collect the fix.** Expect the fix report in the same report file, appended once the covering tests have run again. It starts with a `## Fix round <R>` heading. Its reply follows the short contract.
8. **Check evidence.** The fix report must show the covering tests, the command and its output. Review waits until it does.
9. **Package.** Run `bash scripts/review-package -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE FIX_BASE HEAD` by absolute path. `FIX_BASE` is the head the previous round saw.
10. **Review.** Call `review-change` with the inputs from its Inputs section. In a one-task plan, also pass the spec and plan from SKILL.md Step 3. Pass `FIX_BASE` as range base; round 1's base stays the task-start `BASE`.
11. **Sort the round's output.**

    | Reported | Goes to |
    |---|---|
    | New Critical or Important breakage in the fix diff | The open list |
    | A new `scope` finding, at any severity | The open list |
    | An observation outside the task's scope | The ledger, as a deferred minor |
    | A `pre-existing` finding | The pre-existing route in step 2 |
    | A "Cannot verify from diff" item | [cannot-verify.md](cannot-verify.md), as in a task review; a confirmed gap joins the open list |

    None of these lengthen the loop.
12. **Log the round.** X counts the earlier findings, `pre-existing` aside, that `review-change` marks ADDRESSED. Y counts the findings from step 3's fix message that it marks NOT ADDRESSED, plus the findings step 11 sends to the open list. The one-liners name each Y finding, with `(new)` on those first raised this round.

## Rules

- A plan mandate never justifies dismissing a finding.
- A fix that contradicts the plan waits for its recorded ruling.
- Your session fixes nothing itself. Its context serves coordination, and your own fix would bypass review.
- The cap: the review after fix round 2 still shows an open Critical, Important or `scope` finding, `pre-existing` aside.
- At the cap you stop the whole plan. You park nothing and start no next task.
- Before reporting at the cap, run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>`.
- If that cleanup exits neither 0 nor 4, name the exit code and quote its stderr in the cap report.
- If that cleanup exits 4, run `python3 <abs>/scripts/opencode_implement.py list --run-dir <workspace>` and write `OpenCode cleanup failed: <ids from list>`. Include those `OpenCode cleanup failed:` lines in the cap report to the operator. Quote cleanup's stderr in the cap report too.
- If that cleanup exits 7, also write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` stderr lines, when it has any. Include those lines in the cap report too.
- After the cap line, report the open findings and every `pre-existing:` ledger line to the operator. In the cap report, list the ids of every `OpenCode cleanup failed:` ledger line, each once. Leave out ids with a later `OpenCode session deleted:` line. This list replaces the lines the exit 4 and exit 7 bullets include. Also list "Rulings I made", per Finish steps 1–2 of final-review.md. Then wait.

## Ledger lines

```
Task <N>: minor (deferred): <one-liner>
# before any round 2 fixer starts or resumes:
Task <N>: fix round 2 dispatched (FIX_BASE <b7>)
# after each fix round R:
Task <N>: fix round <R>/2 (<X> addressed, <Y> open — <finding one-liners>; commits <a7>..<b7>)
# when the cap is reached:
Task <N>: stopped at the cap — <finding one-liners>
# when a rule writes one cleanup run's failed ids, joined by spaces:
OpenCode cleanup failed: <id> <id> …
```
