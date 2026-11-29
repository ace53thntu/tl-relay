Read this when a run-plan implementer reports DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED.

1. Find the status in the reply.
2. NEEDS_CONTEXT: give the implementer the missing context and re-dispatch.
3. DONE_WITH_CONCERNS: read every concern before anything else, then sort each one.

   | Concern | Do |
   |---|---|
   | Correctness or scope | Settle it first, in every lane: resume the implementer, or rule on it in the ledger. Then continue as for an observation. |
   | Observation only, such as "this file is getting large" | Note it. Then send the task to review, or to completion in the design-doc lane. |

4. BLOCKED: diagnose the blocker and match it to one row.

   | Blocker | Response |
   |---|---|
   | 1. Missing context | Add context; re-dispatch on the same model |
   | 2. Needs more reasoning | Re-dispatch on a more capable model |
   | 3. Task too large | Split it into smaller pieces |
   | 4. The plan is wrong | Rule on the correction, write the ruling to the ledger, re-dispatch carrying it |

## OpenCode tasks

Write `Task <N>: opencode attempt <k> started` before each attempt (k = 1, 2). Each attempt has one task review, at most one fix round and one closing review. An OpenCode failure is `BLOCKED`, a `NEEDS_CONTEXT` the plan cannot answer, exit 4, or any open finding after the closing review (NOT ADDRESSED or new), which fails the attempt. Each writes `Task <N>: opencode attempt <k> failed — <reason>`.

- A `NEEDS_CONTEXT` the plan answers resumes the session. It is no failure. The resume command, and the fix-round command, is:

  ```
  python3 <abs>/scripts/opencode_implement.py run --run-dir <workspace> --worktree <worktree> --task <N> --brief <brief> --report <report> --model <model> --allow-repo … --affects … --session <id> --message-file <file>
  ```

  `<id>` is the id on the task's latest `OpenCode session: <id> (task <N>)` ledger line.
- Every reset to `BASE` on the OpenCode path is `git -C <worktree> reset --hard <BASE>` followed by `git -C <worktree> clean -fd`.
- Attempt 2: reset to `BASE`, write `Task <N>: opencode attempt 2 started`, then a fresh `run` without `--session`.
- Fallback procedure, after two OpenCode attempts fail, on exit 3, or on exit 2 after a started attempt: reset to `BASE`, run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`, write `Task <N>: fallback to sonnet — <reason>`, then dispatch Sonnet through the normal template. Sonnet starts at review round 1 with the full cap.

- An escalation always gets an answer.
- A stuck implementer needs a changed input. An unchanged retry on the same model is not allowed.
