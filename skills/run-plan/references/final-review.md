Read this when a run-plan plan has every task complete.

## Contents

- Whole-branch review
- Finish
- Goal mode
- Ledger lines

## Whole-branch review

In the design-doc lane there is no final review. Go straight to Finish.

**Skip.** Skip this whole section when all three hold:

- the plan has exactly one task;
- that task's review ran one round, with no fix round, no second OpenCode attempt and no fallback to Sonnet;
- that round's range base is the branch's merge base, computed as in step 1, and its head is the current `HEAD`.

The ledger proves the last two: the task's `complete (commits <base7>..<head7>` line matches the merge base and `HEAD`, and the task has no `fix round`, `opencode attempt 2 started` or `fallback to sonnet` line.

The skip relies on that task review: SKILL.md Step 3 gave it the plan and any reachable spec.

Triage each `minor (deferred)` line yourself. If you rule that a `minor (deferred)` line must be fixed before merge, do not skip: run step 1 onward. Otherwise write one `Ruling:` line per minor, then write `Final: skipped — task review covered <base7>..<head7>` to the ledger. Go to Finish.

1. **Range.** Compute the branch's merge base, for example `git -C <worktree> merge-base HEAD "$(git -C <worktree> symbolic-ref --short refs/remotes/origin/HEAD)"`. If origin/HEAD is unset, run `git -C <worktree> remote set-head origin --auto` once, then rerun.
2. The merge base serves twice: as the range base, and as round 1's base in every final-review round.
3. **Package.** Run `bash scripts/review-package -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE MERGE_BASE HEAD` by absolute path.
4. **Review.** Give `review-change` the printed path as the diff. Also give it the ledger's deferred-minor lines; it decides which need fixing before merge. Pass the spec and plan through its `Spec and plan` input, or the plan alone when no spec was reachable.
5. **Pre-existing.** Log each `pre-existing` finding as `Final: pre-existing: <one-liner>`. That holds for this round and for the fix-wave review. These stay out of the fix wave. Settle each "Cannot verify from diff" item per [cannot-verify.md](cannot-verify.md), in this round and in the re-review.
6. **Fix wave.** If any finding not flagged `pre-existing` remains, write `Final: fix wave (FIX_BASE <sha7>, <K> findings) — <finding one-liners>`. Then dispatch ONE fix subagent. It gets the complete findings list. With none, write `Final: complete (<base7>..<head7>)` and go to Finish.
7. **Re-review.** After a fix wave, run exactly one more `review-change` round over the fix range, with the same spec and plan. A capped rerun under [cannot-verify.md](cannot-verify.md) replaces that round and is no second re-review.
8. For that round, run `bash scripts/review-package -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE FIX_BASE HEAD` by absolute path. `FIX_BASE` is the head the previous round saw.
9. Round 1's base stays the merge base.
10. **Residuals.** Adjudicate what the round reports, and log each decision. Settle each "Cannot verify from diff" item per [cannot-verify.md](cannot-verify.md).

| After the re-review | Do |
|---|---|
| Nothing open except `pre-existing` | Write `Final: complete (<base7>..<head7>)`, then go to Finish |
| Findings still open, `pre-existing` aside | The plan stops as at the fix-loop cap in references/fix-loop.md, but runs only this row's cleanup. Write `Final: stopped at the cap — <finding one-liners>`. Run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>` (on exit 4, write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` stderr lines, when it has any, quote cleanup's stderr and carry on; on any other non-zero exit, name its exit code and quote its stderr; on exit 7, also write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` and `kept <id>:` stderr lines, when it has any), report the findings, every `pre-existing:` ledger line and the ids of any `OpenCode cleanup failed:` lines, each once, except ids with a later `OpenCode session deleted:` line, to the operator. Also list "Rulings I made", per Finish steps 1–2. Then wait. |

- Dispatch one fixer for the whole list. In one observed run, a fixer per finding cost more than every task in the plan combined, because each fixer rebuilt context and re-ran suites.
- A second fix wave never runs.

## Finish

With the header note `Caller publishes`, in goal mode too, do steps 1 to 5 and 8, then return the lists to the caller. It publishes.
In goal mode without that note, do steps 1 to 3, then follow [Goal mode](#goal-mode). It says when steps 4, 5 and 8 run. Step 7 holds for each push.

1. **Rulings.** Collect every ledger line containing `Ruling:`, before you delete anything. Preflight rulings and adjudications count alike.
2. List them in the final message under "Rulings I made". Keep the order you made them in, each with its cost if wrong. A ruling keeps its `[<key_class>]` tag.
3. **Pre-existing.** Collect every `pre-existing:` ledger line under "Pre-existing findings". Each keeps its severity; the operator decides when to fix it. When the ledger holds `Final: skipped`, list each `minor (deferred)` line under "Deferred minors"; the operator decides on each.

   **Shift left.** Before the cleanup, read every finding in the `fix round`, `minor (deferred)`, `pre-existing` and `Final: fix wave` lines. Compare the mistakes and not the words, because two reviews can describe one mistake in different words. Then act on this table:

   | The findings | In the final message |
   |---|---|
   | Two or more are the same mistake | Propose one check, under the heading "Shift left" |
   | One is a security defect: someone can read, change or do what they may not | The same, even for a single finding |
   | Neither | No check and no heading |

   The proposal names the findings with their tasks. It names the earliest check that refuses every instance of the mistake: a type, else a lint rule, else a test that scans all instances. It says how to show that the check fails without the fix. The check is a separate change, and the operator decides on it.

4. **Cleanup.** First run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>`, also under `Keep workspace`. If cleanup exits neither 0 nor 4, stop and ask the operator under condition 1, naming its exit code and stderr. Skip `rm -rf <workspace>` and push nothing. Send the steps 1–3 lists with that question. On exit 7, first write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` and `kept <id>:` stderr lines, when it has any. With that question, also send the ids of every `OpenCode cleanup failed:` ledger line, each once. Leave out ids with a later `OpenCode session deleted:` line. If cleanup exits 4, write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` stderr lines, when it has any. Then skip `rm -rf <workspace>`, and carry on. Quote cleanup's stderr in the final message. Collect every `OpenCode cleanup failed:` ledger line. List each of their ids once in the final message, except ids with a later `OpenCode session deleted:` line. Do it once cleanup has run and before any delete, so a failure in this cleanup is included. Finish reports those ids. When cleanup exited 0, run `rm -rf <workspace>` once two things hold. The final review is clean apart from `pre-existing` findings, or it was skipped, by the design-doc lane or by the one-task skip. Its fixes are merged. When the ledger header holds `Keep workspace`, skip the delete. Find that note per Setup step 5 of `SKILL.md`. The caller reads the ledger there and removes the workspace.
5. After the delete, git history holds the record. With `Keep workspace`, the kept ledger holds it until the caller removes it.
6. **Push.** Push and open a PR only on the operator's word. In goal mode, follow [Goal mode](#goal-mode) instead. The header note `Caller publishes` outranks both: push nothing, open no PR and run no merge gate.
7. Follow any push or identity rule in the project `CLAUDE.md`; otherwise push to its own `origin`, unchanged.
8. **Plan status.** Read the default branch of each repo in the plan's `affects:`. When every one holds the plan's change and no task or controller stage is open, set `status: done` in the plan's frontmatter. Add the field if it is missing. Otherwise leave the status as it is, and name in the final message what is still open. Change the plan file the way the project's `CLAUDE.md` says to change that repo.

- Every ruling in the ledger reaches "Rulings I made", with no exceptions.
- The operator learns of decisions made in their name through that list and nowhere else. Delete the workspace first, and those rulings become secret.
- Delete only this plan's workspace, and leave every neighbouring directory under `<runtime>/plan-runs/` untouched: each one is another plan's.

## Goal mode

[Goal mode](../../using-tl-relay/config.md#autonomy) replaces the operator's word for the push and the pull request. The header note `Caller publishes` switches this section off.

Take each code branch through steps 1 to 5. Then take the branch that holds the spec and the plan through the same steps, as the last one. Set the plan's status there first, per Finish step 8, when every other repository in `affects:` holds the change. When the plan has no branch of its own, do Finish step 8 in step 6. Never add a commit to a reviewed branch for it.

1. **Rebase.** Fetch first. When the remote branch holds a commit that you did not push, take it in with `git merge --ff-only`. When that fails, leave the pull request open and report the commit. Then rebase on the default branch.
2. **Review.** A code branch has its final review, or its task review when the one-task skip applied. After a fix wave, the final review and its re-review count together. Findings still open there are stop 4 of `SKILL.md`, and you publish nothing. For a branch of documents only, dispatch a fresh reviewer on `model: opus`, `effort: high`, on the whole branch diff after the last edit.

   Any branch needs a new review of its whole diff after a conflict that you resolved, after a commit that you took in, and when the gate says that the record covers another change. For a code branch, that is a `review-change` round, and its record has the kind `final-review`.

   A documents review or a new review counts only when it leaves no open finding except `pre-existing` ones. Fix the others through one fixer and review the whole diff again, two reviews at most. Count them afresh for each reason, apart from the fix wave of the final review.

   With findings still open after that, write no record and run no gate. When they are on a code branch, push nothing more of any branch and open no pull request. Stop the whole plan and report the findings, as stop 4 of `SKILL.md` does. When they are on the branch of documents, still do step 4, and name each open finding in the body of its pull request.
3. **Record.** Skip this step when `autonomy.merge` does not name the repository. Otherwise write `<runtime>/merge-records/<repo>-<head12>.json` as `{"kind": "<kind>", "base": "<sha>", "head": "<sha>"}`. The kind is `final-review`, `task-review` or `doc-review`. Take both full commit ids from the range that was reviewed, as it stood before any later rebase. After a fix wave, it runs from the base of the final review to the head of the re-review. Reviewers read every line of it between them. Never write a record for a line that no reviewer read. A rebase without a conflict keeps the record as it is.
4. **Pull request.** Push the branch and open the pull request. After a rebase of a branch you pushed before, push it with `--force-with-lease=<branch>:<sha>`, where `<sha>` is the last remote commit that you pushed or took in. When git refuses, someone else pushed: go back to step 1. Under "Decided for veto", the body lists every decision you made without the operator, with the rejected option: each ruling, the approach of the design doc and the choices of the plan. Leave out local paths and private names. When the diff touches a migration, auth, payment or Temporal code, the first line of the body says which.
5. **Merge gate.** Skip this step when `autonomy.merge` does not name the repository. Before each run, wait until every GitHub check that the repository runs on a pull request has started and ended. List them with `gh pr checks <number>` until each one is there, then add `--watch`. An empty list right after a push is no proof that the repository has none. A repository without such checks needs no wait. Then run this in the background, because its checks can take longer than one shell call, and wait for its result:

   ```
   python3 -E <abs>/scripts/merge_gate.py merge --config <workspace config> --worktree <worktree> --pr <number> --record <record>
   ```

   `<abs>` is the installed skill, never the worktree under test.

   | Result | Do |
   |---|---|
   | `merged` | Run `git pull --ff-only` in the main checkout. Treat the worktree as the workspace `CLAUDE.md` says |
   | `not rebased` or `moved while the checks ran` | Do steps 1 to 4 again and run the gate again |
   | `GitHub check not green`, for a check that still runs | Wait for it and run the gate again |
   | `the review record covers another change`, after a rebase | The default branch changed one of your files. Get a new review per step 2, then do steps 3 to 5 again |
   | Any other reason, an error, or a third run without a merge, whatever its reason | Leave the pull request open and report every reason |

   Never merge in another way, and never change the config, the record or a check to get a pass.
6. **Close.** When the last branch has been through these steps, do Finish steps 4 and 5, and step 8 when the plan has no branch of its own. Keep the workspace while a code branch is not merged. Then send the closing report of this plan: the lists of Finish steps 2 and 3, the pull requests, what merged, and what waits for the operator.
7. **Next.** When the approved goal still has open work, such as the next plan, start it in the same turn. Otherwise stop.

## Ledger lines

Whole-branch review step 5 writes this format:

```
Final: pre-existing: <one-liner>
```

The one-task skip writes this format:

```
Final: skipped — task review covered <base7>..<head7>
```

The fix wave, a finished final review and its cap write these formats:

```
Final: fix wave (FIX_BASE <sha7>, <K> findings) — <finding one-liners>
Final: complete (<base7>..<head7>)
Final: stopped at the cap — <finding one-liners>
```

`FIX_BASE` is the head round 1 saw. `<K>` counts the findings sent to the fixer, and the one-liners name them. The complete range runs from the merge base to the head the last round saw.
