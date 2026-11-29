Read this when run-plan setup finds a ledger at `<workspace>/progress.md`.

1. Check ownership on the first line. If it names another plan file, the ledger belongs to that plan. Leave it and start your own fresh.
3. If the first line names your plan file, find each task's latest status line. Skip the finding records listed below.
   On resume, add each caller note the ledger header lacks, inserting it in the header and never at the end. Add the gate note only when the ledger records no plan gate of its own. That means the header lacks `Own plan gate: ran`. A note already present keeps its value, except `Keep workspace`. Set `Keep workspace` as the current invocation passes it: add it when passed, remove it when not.
4. Act on that line per task. Lines after the latest `opencode attempt <k> started` belong to that attempt. Sonnet `fix round <R>/2` lines and the cap count only after the task's `fallback to sonnet` line:

   | Task's latest status line | Meaning | Do |
   |---|---|---|
   | `Task <N>: complete …` | DONE | Never dispatch it again |
   | `Task <N>: opencode attempt <k> fix round …` | Inside an OpenCode attempt | Y above 0 means the attempt failed: write `attempt <k> failed`, then act on the next two rows. Y at 0: the attempt's closing review decides |
   | `Task <N>: fix round <R>/2 …` | Inside the fix loop; the review closing round <R> has run | Y above 0 after round 1: start fix round 2. Y above 0 after round 2: write the cap line, report to the operator and wait. Y at 0: write the completion line |
   | `Task <N>: stopped at the cap …` | Waiting on the operator's word | Never re-dispatch it; resume nothing |
   | `Task <N>: opencode attempt 1 failed …`, other than a model mismatch | Attempt 1 is over | Reset to the sha on the task's attempt-1 line (`reset --hard`, then `clean -fd`), write `attempt 2 started (BASE <sha>)`, run fresh |
   | `Task <N>: opencode attempt <k> failed — model mismatch …`, or `attempt 2 failed …`, with no `fallback to sonnet` line | The task goes to the fallback, never to attempt 2 on a mismatch | Do the fallback procedure in handling-reports.md |
   | `Task <N>: fallback to sonnet …` with nothing after it | Sonnet is next | Dispatch Sonnet fresh, at review round 1. Only `fix round` lines after it count |
   | `Task <N>: opencode attempt <k> started` with no later line | The attempt's outcome is unknown | Run `opencode_implement.py list --run-dir <workspace> --task <N>` and check the worktree, then treat it as a failed attempt |
   | None, though the task has other lines | Review round 1 done at most | Resume at that review |

5. With no task waiting at the cap, pick up at the first task that lacks a `Task <N>: complete` line.

- These are finding records. They never change a task's position:

  ```
  Task <N>: pre-existing: …
  Final: pre-existing: …
  minor (deferred)
  Ruling:
  ```

- `OpenCode session:` and `OpenCode session deleted:` lines are finding records: skipped when finding a task's status line.
- On resume, run `python3 <abs>/scripts/opencode_implement.py list --run-dir <workspace>`. If the plan is complete or stopped, run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>`.
- Any `Final: pre-existing:` line proves the final review ran. A second fix wave never starts.
- The Finish report needs every `pre-existing:` line, so keep them all.
- One line per finding: skip writing one when that task or the final review already lists it.
