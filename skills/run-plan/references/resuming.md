Read this when run-plan setup finds a ledger at `<workspace>/progress.md`.

1. Check ownership on the first line. If it names another plan file, the ledger belongs to that plan. Leave it and start your own fresh.
3. If the first line names your plan file, find each task's latest status line. Skip the finding records listed below.
   On resume, add each caller note the ledger header lacks, inserting it in the header and never at the end. Add the gate note only when the ledger records no plan gate of its own. That means the header lacks `Own plan gate: ran`. A note already present keeps its value, except `Keep workspace`. Set `Keep workspace` as the current invocation passes it: add it when passed, remove it when not.
4. For an opencode-marked task that has a `Task <N>: opencode attempt 1 started` line, check for a fallback. That line means the workspace config enabled OpenCode. When it has no `Task <N>: complete` line and no `Task <N>: fallback to sonnet` line, fall back at once. Its other lines do not change this. Run `git -C <worktree> reset --hard <BASE>` with the sha on the task's `opencode attempt 1 started (BASE <sha>)` line. Then run `git -C <worktree> clean -fd`. Then run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace> --task <N>`. If that cleanup exits 4, follow handling-reports.md: write `OpenCode cleanup failed: <ids from list>` and carry on. Write `Task <N>: fallback to sonnet — resumed mid-attempt`. Then dispatch Sonnet fresh, at review round 1 with the full cap. If the attempt-1 line has no BASE, stop and ask the operator, since there is nothing to reset to. After a `fallback to sonnet` line the Sonnet rows below apply. They count only `fix round <R>/2` and cap lines written after that fallback line. A task with no attempt line follows the normal rows. This applies only to opencode-marked tasks; plain Sonnet tasks keep today's counting with no fallback condition.
5. Act on that line per task. A batch acts as one unit, per the `in batch` bullet below:

   | Task's latest status line | Meaning | Do |
   |---|---|---|
   | `Task <N>: complete …` | DONE | Never dispatch it again |
   | `Task <N>: fix round <R>/2 …` | Inside the fix loop; the review closing round <R> has run | Y above 0 after round 1: start fix round 2. Y above 0 after round 2: write the cap line, then report and wait as fix-loop.md's Rules say. Y at 0: write the completion line |
   | `Task <N>: stopped at the cap …` | Waiting on the operator's word | Never re-dispatch it. Take the open findings from the cap line. Report again as fix-loop.md's Rules say, then wait |
   | `Task <N>: fallback to sonnet …` with nothing after it | Sonnet is next | Dispatch Sonnet fresh, at review round 1 |
   | None, though the task has other lines | Review round 1 done at most | Resume at that review. A batch or a `dispatched` task with no report file goes back to dispatch, per the bullets below |

6. With no task waiting at the cap, pick up at the first task that lacks a `Task <N>: complete` line.

7. With every task complete, act on the latest `Final:` status line:

   | Latest `Final:` status line | Do |
   |---|---|
   | `Final: complete …` or `Final: skipped …` | Go to Finish |
   | `Final: stopped at the cap …` | Start nothing and write no cap line. Take the open findings from the cap line. From its cleanup step on, report again as final-review.md's `Findings still open` row says, then wait |
   | `Final: fix wave (FIX_BASE <sha>, …) — …` | Start no fix wave. First run the live-run check from the "Before either dispatch" bullet below, with `FIX_BASE` as `<sha>`. The fixer counts as the lost run. It has no report file, so skip that bullet's last step. Then stop and ask the operator, under condition 7, in any of these cases. `git -C <worktree> status --porcelain` lists edits. `git -C <worktree> rev-parse HEAD` starts with `FIX_BASE`. `git -C <worktree> merge-base --is-ancestor FIX_BASE HEAD` exits non-zero. `git -C <worktree> rev-list --merges FIX_BASE..HEAD` prints a commit. Otherwise run the re-review over `FIX_BASE..HEAD`, per final-review.md step 7, with the line's findings as findings already reported |
   | None, and no line shows an earlier fix wave | Follow final-review.md from its top |
   | None, but a line shows an earlier fix wave | A fix wave may already have run. Stop and ask the operator, under condition 7 |

- A line shows an earlier fix wave when it starts with `Final`. Leading `#`, `-`, `*` or `>` marks and spaces do not count. It is no finding record and holds `fix wave`, `fix-wave` or `fixwave`, ignoring letter case.

- These are finding records. They never change a task's position:

  ```
  Task <N>: pre-existing: …
  Final: pre-existing: …
  Final: skipped — …
  minor (deferred)
  Ruling:
  OpenCode cleanup failed:
  ```

- From step 3 on, match each ledger line after skipping its leading `#`, `-`, `*` or `>` marks and spaces.
- `OpenCode session:` and `OpenCode session deleted:` lines are finding records: skipped when finding a task's status line.
- On resume, run `python3 <abs>/scripts/opencode_implement.py list --run-dir <workspace>`. If the plan is complete or stopped, run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>`.
- A `Final: pre-existing:` line is a finding record and decides nothing. Step 7's status lines, `Final: skipped` included, decide the final review.
- A `Final: skipped` line proves the final review is done. No fix wave starts.
- The Finish report needs every `pre-existing:` line, so keep them all.
- One line per finding: skip writing one when that task or the final review already lists it.
- A `Task <N>: in batch <list> (BASE <sha>)` line is no status line. It ties the tasks in `<list>` together: resume them as one unit. Use the most advanced status any of them shows, in this order: none, fix round 1, fix round 2, complete. Copy that line for each task that lacks it, with that task's number. Then act on it once for the batch. A cap line on any of them holds the whole batch.
- A batch at status none with no report file at its first task's report path has no reply from its implementer. Dispatch it again per `batching.md`. Its BASE is the sha on its `in batch` line, not the current HEAD. Keep every commit after that sha. Tell the new implementer which commits `git -C <worktree> log --oneline <sha>..HEAD` lists. Put that list in the template's Context cell. When `git -C <worktree> status --porcelain` lists edits, tell it they come from the lost run. Its implementer reported nothing, so this is no retry. Keep its `in batch` lines and write no new ones. With the report file present, run the live-run check below. Then, when `git -C <worktree> status --porcelain` lists edits, rename the report file to `<report path>.lost` and follow this bullet as with no report file. Otherwise run `python3 <abs>/scripts/opencode_implement.py status --report <report path>`. It prints the report's status token, parsed by the rule `run` applies to an OpenCode reply. Handle that token as the lost reply under Step 2 of `SKILL.md`, with BASE `<sha>`. This wins over this file's step 5 row `Resume at that review`. When it exits 1, no status line in the report counts, so resume at review round 1 over `<sha>..HEAD`. Exit 6 means it could not read the report, so no status in it counts. Then rename the report file to `<report path>.lost` and follow this bullet as with no report file. Exit 2 means a relative, missing or directory path: fix the path and run it again.
- A `Task <N>: dispatched (BASE <sha>)` line is no status line. A task at status none with that line and no report file at its report path has no reply from its implementer. Dispatch it again alone, under Step 1 of `SKILL.md`. Its BASE is the sha on its `dispatched` line, not the current HEAD. Keep every commit after that sha. Tell the new implementer about those commits and the lost run's edits, as the bullet above says for a batch. Keep its `dispatched` line and write no new one. With the report file present, run the live-run check below. Then, when `git -C <worktree> status --porcelain` lists edits, rename the report file to `<report path>.lost` and follow this bullet as with no report file. Otherwise run `python3 <abs>/scripts/opencode_implement.py status --report <report path>`. It prints the report's status token, parsed by the rule `run` applies to an OpenCode reply. Handle that token as the lost reply under Step 2 of `SKILL.md`, with BASE `<sha>`. This wins over this file's step 5 row `Resume at that review`. When it exits 1, no status line in the report counts, so resume at review round 1 over `<sha>..HEAD`. Exit 6 means it could not read the report, so no status in it counts. Then rename the report file to `<report path>.lost` and follow this bullet as with no report file. Exit 2 means a relative, missing or directory path: fix the path and run it again. In the next two bullets, its brief counts as the briefs.
- Before either dispatch, check for a live lost run. When the platform lists the lost run as a running task, wait for it under Waiting on subagents in `SKILL.md`. Its finish notice means it stopped: skip the timestamp checks and go to this bullet's last step. `find <worktree> -path '*/.git' -prune -o -type f -mmin -10 -print | git -C <worktree> check-ignore --stdin -n -v | grep '^::'` lists recent edits to files git does not ignore. `git -C <worktree> log --since='10 minutes ago' --oneline <sha>..HEAD` lists the lost run's recent commits. Any output means its implementer is still running. After output, wait one stretch under Waiting on subagents in `SKILL.md`, then check again, three checks at most. No output means it counts as stopped, so the Task loop's running-implementer row does not apply. Output on the third check is a stop under condition 1, even in a file a brief names; the next bullet covers only a stopped run. Dispatch nothing and ask the operator: a second implementer would overwrite live work. Once both print nothing, look for the report file again.
- Tell the new implementer to keep each uncommitted lost-run edit its briefs ask for. Tell it to revert every other edit in a file its briefs name. Tell it to list both kinds in its report. Name each edit by file; its values stay in the briefs. For those edits, this wins over the template's Files table and is no stop under condition 1. An edit in a file no brief names is a stop under condition 1: ask the operator before that dispatch. Handle its reply under Step 2 of `SKILL.md`; the lost run counts as no failure or retry.
