Read this when a run-plan implementer reports DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED.

1. Find the status in the reply.
2. NEEDS_CONTEXT: give the implementer the missing context and re-dispatch. When it found no behaviour to test, decide between two answers, then resume it. Either write `Ruling: Task <N> exempt from test-first: <reason> — <why> — <cost>`, and pass that reason to `--exempt` later. Or name the behaviour to test. When the failing test of a bug was committed before the task, rule the exemption and name that test in its reason.
3. DONE_WITH_CONCERNS: read every concern before anything else, then sort each one.

   | Concern | Do |
   |---|---|
   | Correctness or scope | Settle it first, in every lane: resume the implementer, or rule on it in the ledger. Then continue as for an observation. |
   | Observation only, such as "this file is getting large" | Note it. Then run the red check and send the task to review, or to completion in the design-doc lane. |

4. BLOCKED: diagnose the blocker and match it to one row.

   | Blocker | Response |
   |---|---|
   | 1. Missing context | Add context; re-dispatch on the same model |
   | 2. Needs more reasoning | Re-dispatch on a more capable model |
   | 3. Task too large | Split it into smaller pieces |
   | 4. The plan is wrong | Rule on the correction, write the ruling to the ledger, re-dispatch carrying it |

## OpenCode tasks

Write `Task <N>: opencode attempt <k> started (BASE <sha>)` before each attempt (k = 1, 2). Log the attempt's fix round as `Task <N>: opencode attempt <k> fix round (<X> addressed, <Y> open — <finding one-liners>)`. Each attempt has one task review, at most one fix round and one closing review. A capped rerun under [cannot-verify.md](cannot-verify.md) replaces its review and adds none. An OpenCode failure is `BLOCKED`, a `NEEDS_CONTEXT` that neither the plan nor your ruling on test-first can answer, a red check that fails again after the attempt's one fix or check round, exit 4, or any open finding after the closing review (NOT ADDRESSED or new), which fails the attempt. Each writes `Task <N>: opencode attempt <k> failed — <reason>`.

- A `NEEDS_CONTEXT` that the plan or your ruling on test-first answers resumes the session. It is no failure. The resume command, and the fix-round command, is:

  ```
  python3 <abs>/scripts/opencode_implement.py run --run-dir <workspace> --worktree <worktree> --task <N> --brief <brief> --report <report> --model <model> --allow-repo … --affects … --session <id> --message-file <file>
  ```

  `<id>` is the id on the task's latest `OpenCode session: <id> (task <N>)` ledger line.
- Every reset on the OpenCode path, resume rows included, is `git -C <worktree> reset --hard <BASE>` followed by `git -C <worktree> clean -fd`. `<BASE>` is the sha on the task's attempt-1 line.
- Attempt 2: run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`, reset, write `Task <N>: opencode attempt 2 started (BASE <sha>)`, then a fresh `run` without `--session`.
- Fallback procedure, after two OpenCode attempts fail or on exit 3: run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`, reset, write `Task <N>: fallback to sonnet — <reason>`, then dispatch Sonnet through the normal template. Sonnet starts at review round 1 with the full cap.
- If either cleanup exits neither 0 nor 4, stop and ask the operator under condition 1, before the reset. Quote its exit code and stderr to the operator. If it exits 4, write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` stderr lines, when it has any. Then carry on. Finish, a cap report or an operator-ended run lists those ids.
- Exit 5, and exit 2 before an attempt started (the run is attempt 1's first run: no `--session`, k=1), write a `Ruling:` line and the `fallback to sonnet` line, with no reset and no cleanup.
- Exit 8 before an attempt started follows the exit 5 rule. Exit 8 after an attempt started follows the exit 2 rule for a started attempt.
- Exit 9 stops the run under condition 2. Write `Task <N>: stopped — secret guard (exit 9; <run>)`, quote stderr to the operator and dispatch no implementer until the guard works. Then run the same full command again as the same attempt, context file included, with no cleanup, no reset and no new `opencode attempt` line. Handle its exit under Step 2 of `SKILL.md`.
- Exit 10 alone is no attempt failure. Rerun once under Step 2 of `SKILL.md`, with the same `--session`, `--message-file` and `--context-file` flags. A second exit 10 in a row follows the exit 8 rule above.
- Treat exit 2 after an attempt started (the run carries `--session` or is k=2) as an attempt failure. It follows the failure and fallback rules above, reset included.
- Exit 3 writes `Task <N>: opencode attempt <k> failed — model check failed (exit 3)`, which covers a model mismatch and an export failure, then the fallback procedure at once.

- An escalation always gets an answer.
- A stuck implementer needs a changed input. An unchanged retry on the same model is not allowed.
