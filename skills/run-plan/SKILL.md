---
name: run-plan
description: Use when this session must execute an implementation plan and a fresh subagent takes each of its independent tasks
---

# run-plan

run-plan carries a written plan through this session. A new implementer subagent takes each task, or each batch from [references/batching.md](references/batching.md), and one `review-change` round checks it.
After the last task, one broad `review-change` covers the whole branch, unless a one-task plan's single task-review round already covered it. The design-doc lane skips both kinds of review.

**The routing section** means the `route-subagents` skill. **REQUIRED SUB-SKILL:** read it before the first dispatch.
**The design-doc lane** is the lane that section defines. Wherever it applies below, task review and final review drop out.
With no subagent tool, each role runs in the main session, in order, whichever routing source applies.

**Why subagents.** The controller's context is the scarce resource, and coordination across the plan needs all of it.
So each task, or each batch, goes to a subagent that starts blank and sees none of this session's history.
You, the controller, write the exact context it needs and nothing beyond.

## Stop only for

1. An irreversible or destructive operation.
2. A security-sensitive action.
3. A merge, a publish, a shared-branch push, or a similar act beyond this worktree. Convention puts each one to the operator first. In [goal mode](../using-tl-relay/config.md#autonomy), two acts are no stop: pushing the plan's own branch and the branch of its documents, each with its pull request, and a merge that `merge_gate.py` performs. [references/final-review.md](references/final-review.md) holds their steps.
4. The fix-loop cap: after review round 3, the task still has open findings other than `pre-existing` ones, or both rounds are used and the red check still fails or a review leaves such a finding. An OpenCode task reaches the cap only after a `fallback to sonnet` line; before it, open findings after an attempt's closing review fail that attempt (the `Task <N>: opencode attempt <k> started (BASE <sha>)` line opens it).
5. A plan so broken that each possible next step is a guess.
6. A review round reports `findings may be capped` while the ledger already holds its exact rerun ruling (references/cannot-verify.md).
7. A resumed fix round or final review whose state neither the ledger nor git settles.

| Condition | Action |
|---|---|
| 1, 2, 3, 5, 6 or 7 | Stop and ask the operator |
| 4, the cap | Report, then wait |
| Every task complete | The run ends normally |
| Anything else | Keep going |

Conditions 1 and 2 judge what a step does, not what it is about. A plan task meets neither when all three facts hold:

- The plan the operator approved names the change. In goal mode, the approved goal card names it instead, or the signed page of the ordered row.
- The result is commits on the plan's branch, so git can revert it.
- No step touches a live or shared system, a credential, or data that nobody can recreate.

An access check in code, or the deletion of tracked files, therefore runs as planned. When a fact fails, judge the step by conditions 1 and 2.

Condition 1 exempts `git -C <worktree> reset --hard <BASE>` followed by `git -C <worktree> clean -fd` on the OpenCode path, at two moments: before attempt 2 and on fallback to Sonnet. `BASE` is the task's own start commit.
When a plan ends, run `python3 <abs>/scripts/opencode_implement.py cleanup --run-dir <workspace>` before reporting: the normal finish, the cap and an operator-ended run. A task's attempt 2 and fallback run it with `--task <N>`. `final-review.md` Finish step 4 and `fix-loop.md` Rules give the exit rules for the finish and the cap. On an operator-ended run's exit 4, write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` stderr lines, when it has any. Quote cleanup's stderr to the operator. In that run, on any other non-zero exit, quote its exit code and stderr to the operator. On exit 7, also write `OpenCode cleanup failed: <ids>` with the ids of its `cannot delete <id>:` and `kept <id>:` stderr lines, when it has any. In that run, after any exit, report the ids of every `OpenCode cleanup failed:` ledger line to the operator, each once. Leave out ids with a later `OpenCode session deleted:` line.
Stops 1, 2, 3, 5, 6 and 7 that wait for the operator and then continue do not clean up.

Keep going means no check-in between tasks, no "Should I continue?", and no progress summary mid-plan.
Chat gets one short line between tool calls at most. Anyone reconstructing the run reads the ledger and the tool output instead.

## Rulings, not stalls

Nobody waits on a human while a plan runs, except at the stops above, which outrank this section. Conflicts, ambiguities and plan defects each get a ruling from you.

| Source | Weight |
|---|---|
| Spec | Binding |
| Plan | The spec's argument; it yields to the spec |
| Your judgment | Settles whatever the other two leave open |

Compare the two failure costs. A bad ruling produces rework that shows in the ledger and can be reverted.
Each question left waiting turns the operator's working day into idle time.

Record the ruling as one ledger line and carry on:

```
Ruling: <what you decided> — <why> — <what it costs if wrong>
```

A decision in one of five key classes (`contract`, `data_model`, `architecture`, `security_release`, `timeline`) carries its class in brackets:

```
Ruling: [<key_class>] <what you decided> — <why> — <what it costs if wrong>
```

Every ruling starts with `Ruling:`, tagged or not.
In goal mode, each `<why>` also names the rejected option, because the operator first reads the ruling in the pull request.

## When to use

| Situation | Do |
|---|---|
| No implementation plan exists yet | Execute by hand, or run `brainstorm` first |
| A plan exists, but its tasks are tightly coupled | Execute by hand, or run `brainstorm` first |
| A plan exists, and its tasks are mostly independent | Run `run-plan` |

## Process flow

```dot
digraph run_plan {
  setup [label="Prepare: isolate the worktree,\ncheck for a ledger, one plan read,\nconflict scan" shape=box];
  more [label="Any task left?" shape=diamond];
  final [label="Branch-wide review and wrap-up\n(see references/final-review.md)" shape=box];
  wipe [label="rm the workspace once the final review\npasses (pre-existing aside) or is skipped,\nor keep it when the caller asked.\nGoal mode: after the PR steps" shape=box];
  finish [label="Push and open a PR\non the operator's say-so\nor in goal mode" shape=box style=filled fillcolor=lightgreen];

  subgraph cluster_task {
    label="Each task";
    send [label="Dispatch from the template\n(./implementer-prompt.md)" shape=box];
    asks [label="Questions from the implementer?" shape=diamond];
    answer [label="Reply in full,\nadd missing context" shape=box];
    build [label="Subagent codes, tests, commits,\nre-reads its diff" shape=box];
    round1 [label="Red check, then package the diff;\nreview-change, round 1" shape=box];
    open [label="Nothing open,\npre-existing aside?" shape=diamond];
    fix [label="Fix loop: open\nreferences/fix-loop.md every round" shape=box];
    done [label="Write the completion line,\ntick the todo" shape=box];
    cap [label="Cap reached:\nreport and wait" shape=box];
  }

  setup -> send;
  send -> asks;
  asks -> answer [label="yes"];
  asks -> build [label="no"];
  answer -> build;
  build -> round1;
  build -> done [label="design-doc lane"];
  round1 -> open;
  open -> done [label="yes"];
  open -> fix [label="no"];
  fix -> done [label="addressed"];
  fix -> cap [label="open after round 3"];
  done -> more;
  more -> send [label="yes"];
  more -> final [label="no"];
  final -> wipe;
  wipe -> finish;
}
```

## Setup

Invoke every script this page names by absolute path, from the working tree running the plan. They live in this skill's `scripts/` directory.

1. **Worktree.** The worktree root is the `CLAUDE.md` section "Worktree location", else `$WORKTREE_ROOT`, else `worktree_dir`, else `<state_dir>/worktrees`, per [config.md](../using-tl-relay/config.md#worktrees). Create one there, or confirm the one you are in.
2. **Branch.** `main` and `master` are off limits for implementation until the operator explicitly agrees.
3. **Workspace.** `bash scripts/sdd-workspace -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE` prints the plan's workspace directory. Pass `<runtime>` as an absolute path, per [config.md](../using-tl-relay/config.md#paths).
4. **Existing ledger.** Look for `<workspace>/progress.md`. When it exists, [references/resuming.md](references/resuming.md) comes first. That file decides whether the ledger is yours and which task is next.
5. **New ledger.** When no ledger exists, start one whose first line is `# SDD ledger — plan: <plan file path>`. A caller may pass `Plan gate passed by caller: <path>`, `Keep workspace` and `Caller publishes`. Header notes start at line 2. The first blank line ends the header; with no notes, line 2 is that blank line. Write each caller note there. Find each header note later by its prefix, after skipping leading `#`, `-`, `*` or `>` marks and spaces.
6. **Plan.** One read is enough. Open a todo for every task, and keep the plan's context and Global Constraints in view.
7. **Spec.** A Spec named by the plan outranks the plan, and plan-internal conflicts resolve in its favour. Read it.
8. **No spec.** Write a ledger note that none was reachable. Rulings made without a spec count as provisional.
9. **Plan gate.** When the ledger header holds `Plan gate passed by caller: <path>`, skip the gate. Record `Ruling: plan gate skipped — caller gate record <path> — <cost>` unless the ledger already holds it. When the header holds `Own plan gate: ran`, skip the gate; it already ran. Otherwise run the gate the routing section prescribes, at most two rounds in goal mode, then write `Own plan gate: ran` in the ledger header. Whoever revises a plan after its gate removes `Own plan gate: ran` before resume.
10. **Conflict scan.** Work through every step of [references/preflight.md](references/preflight.md). The ledger gets the scan's table and every ruling you make on it. Dispatch Task 1 only once steps 9 to 11 are done.
11. **Red check.** Look up the repository in `red_check` of the workspace config, by the last segment of its `origin` URL without `.git`, per [config.md](../using-tl-relay/config.md#red-check). Write its entry as JSON to `<workspace>/red-check.json`. Without an entry, write `Red check: none for <repo>` to the ledger. Each red check step below then drops out.

### Ledger and workspace

Each plan owns one directory under `<runtime>/plan-runs/`.
In this skill, `<workspace>` is the directory `sdd-workspace` prints, not the workspace name of config.md.
Ledger, briefs, reports and review packages all live there.
Every ledger lookup skips leading `#`, `-`, `*` or `>` marks and spaces on each line after the ledger's first.

Todos alone vanish at compaction, along with conversation memory.
Compaction is behind the worst failure on record: controllers that kept no ledger sent completed tasks out to implementers a second time.

| When | Do |
|---|---|
| Context was compacted | Rebuild state from the ledger and `git log`, not from memory. The commits the ledger names exist in git either way. |
| The workspace directory is gone | Rebuild from `git log`. |
| Another plan's directory sits beside yours | Leave it unread and unwritten. |

## Task loop

Your context keeps, for the rest of the session, every byte you paste into a dispatch prompt and every byte a subagent returns.
Every later turn re-reads them. Pass artifacts as files instead.

| Before dispatching | Do |
|---|---|
| Several tasks are the same small edit across files | Read [references/batching.md](references/batching.md) first |
| An implementer is already running | Wait for it; two at once collide on files |

### Step 1 — Dispatch

**You do**

- **Brief.** `bash scripts/task-brief -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE N` writes the plan's Global Constraints and the task's full text to its own file and prints the path. Requirements come from that file alone.
- **Brief warning.** When `task-brief` exits 0 with a `task-brief: warning:` line on stderr, check the brief before dispatch. A warning that calls the brief complete counts too. Compare the brief with the plan. Its `## Global Constraints` block must match the plan's Global Constraints section. After that block, the brief must match the task's section, end at the section's last line and hold nothing after it.
  - **Match.** Write one `Ruling:` line that names every warning, then dispatch. Leave the plan as it is.
  - **Mismatch.** Repair the plan, re-check it, then rule on the outcome.
    - **Repair.** Add, lengthen, swap or remove only the markers of each wrong fence the warnings name. Keep every line inside each block.
    - **Re-check.** Run `task-brief` again for this task and for each task not yet dispatched. Compare this task's brief, and each brief whose task held a repaired fence or was hidden by one. Each other warned brief waits for its own dispatch. Open a todo for each task the repair restores.
    - **Outcome.** Write one `Ruling:` line that names every warning from this task's two runs. Give each warned fence its outcome: repaired, kept as sample text, correct as written or repair failed. When every re-run exits 0 and every compared brief matches, do the After a repair steps, then dispatch this task. A mismatch or a non-zero exit after this task's one repair round is stop condition 5.
  - **After a repair.** Remove `Own plan gate: ran`, per Setup step 9; the gate reruns only on resume. When the plan has an `.html` page beside it, render it again with `scripts/plan_html.py` of `write-plan`.
  - **Never.** Never edit the brief by hand. Never use the dispatch prompt to fill the brief's gap or to disown its surplus.
- **Report path.** Swap `brief` for `report` in the brief's name: `…/task-N-brief.md` becomes `…/task-N-report.md`. A batch takes the first task's report path, per [references/batching.md](references/batching.md).
- **BASE.** Capture `git -C <worktree> rev-parse HEAD` just before dispatching. The review package, every fix-round diff and round 1's range base depend on it. Before a task's `Agent` dispatch outside a batch, write `Task <N>: dispatched (BASE <sha>)` to the ledger, with that sha. Skip it when the task already has a `dispatched` or `opencode attempt` line.
- **Agent id.** The dispatch result names the implementer. Save it: fix rounds resume that agent unless the fix loop escalates.
- **Names in the prompt.** Every prompt you write for a task names the workspace path and the task's brief file, `task-<N>-brief.md`. That includes Scouts, Synthesizers and reviewers. A batch prompt names every brief of its batch. No prompt names the brief of another task. A reviewer's prompt also names its diff file. The metrics script finds the agents of a task by these names.

**You hand over**, in this order, through the [implementer template](implementer-prompt.md):

1. A single line on the task's place in the project.
2. The brief's path, labelled as the first thing to read: requirements, plus exact values to use as written.
3. Interfaces and decisions settled by earlier tasks, which the brief predates.
4. How you resolved any ambiguity you saw in the brief.
5. Where to write the report, and the report contract.
6. Whether CI runs the full suite for this change, from the CI config. Then the red check command with this task's `BASE`, `python3 <abs>/scripts/red_check.py mark --worktree <worktree> --base <BASE> --profile <workspace>/red-check.json`, or the sentence "This repository has no red check". Name a ruling that exempts the task.

Carry a pointer to the ledger entry when an earlier task deferred a finding near this one.
The report file gets everything. The reply to you carries only the status, commits, one test line and concerns.

**OpenCode branch.** A task's mark is the first line of its task section, outside any code block and before the first step, that starts with `**Implementer:**`. Per `write-plan`, that line sits after `**Interfaces:**`. Other text in the brief never counts, a quoted or fenced mark included. A task whose mark is `**Implementer:** opencode`, in a workspace whose config has `implementers.opencode`, skips the `Agent` call and runs:

```
python3 <abs>/scripts/opencode_implement.py run --run-dir <workspace> --worktree <worktree> --task <N> --brief <brief> --report <report> --model <implementers.opencode.model> --allow-repo <each implementers.opencode.repos entry> --affects <each plan affects entry> --context-file <file>
```

- Before each attempt (k = 1, 2), write `Task <N>: opencode attempt <k> started (BASE <sha>)` to the ledger, with the `BASE` captured above.
- Run it through Bash with `run_in_background: true`, then wait for the exit notification.
- When a script file holds this command, name the worktree in the Bash command too: `W=<worktree> bash <script>`. The secret guard reads the Bash command, not the script. Put no heredoc and no command substitution in that Bash command.
- The context file holds what items 1, 3, 4 and 6 above hold today, plus the repo conventions and the commit identity rule the task needs from the project `CLAUDE.md`. In the run dir, the read rules allow only the brief and the report, and the edit rules allow only the report. The script inlines the context file into the prompt.
- Pass absolute `--worktree` and `--run-dir` paths and a plain `--task` number.
- Without the `implementers.opencode` config key, every task goes to Sonnet.

**Never**

- **Exact values in the prompt.** Numbers, magic strings, signatures and test cases appear in the brief and nowhere else.
- **The plan file.** The implementer reads its brief. Opening the full plan is not its job.
- **Pasted history**, such as "state after Tasks 1-3". The observed cost: a 42k-character dispatch, 99% of it old summaries. Limit the prompt to this task and the interfaces it touches; the brief already carries the plan's Global Constraints.
- **Dropping the no-subagents clause.** The template keeps the implementer from spawning helpers or a reviewer. You review after the report, outside the design-doc lane. Each worker-spawned reviewer seen so far repeated your task review, one extra seat per task.

### Step 2 — Read the status

| Implementer returns | You do |
|---|---|
| DONE | In the design-doc lane, skip to Step 5 — Complete the task. Otherwise run the red check below. Then run `bash scripts/review-package -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE BASE HEAD` and give `review-change` the unique path it prints. |
| DONE_WITH_CONCERNS, NEEDS_CONTEXT or BLOCKED | Follow [references/handling-reports.md](references/handling-reports.md), on every occurrence |
| OpenCode exit 0 | Read the printed reply like a subagent reply, then follow the rows above |
| OpenCode exit 2 | A plan or usage defect (relative path, empty task, glob characters in a path). A run before an attempt started (attempt 1's first run: no `--session`, k=1) ran nothing. Write a `Ruling:` line and `Task <N>: fallback to sonnet — <reason>`, with no reset and no cleanup. Then dispatch Sonnet. A run after an attempt started carries `--session` or is k=2. That covers a fix round, a NEEDS_CONTEXT resume and attempt 2. Its exit 2 is an attempt failure. Follow the failure and fallback rules in handling-reports.md, reset included |
| OpenCode exit 3 | Model mismatch or export failure. Write `Task <N>: opencode attempt <k> failed — model check failed (exit 3)`, then follow the full fallback procedure in handling-reports.md at once |
| OpenCode exit 4 | OpenCode failed or returned no status. One failed attempt; see handling-reports.md |
| OpenCode exit 5 | Repo not allowed. Write a `Ruling:` line and `Task <N>: fallback to sonnet — <reason>`, with no reset and no cleanup since nothing ran, then dispatch Sonnet |
| OpenCode exit 8 | The worktree tracks a protected file, so the secret guard refuses it. Nothing ran. Before an attempt started, write a `Ruling:` line and `Task <N>: fallback to sonnet — <reason>`, with no reset and no cleanup, then dispatch Sonnet. After an attempt started, treat it as exit 2 after an attempt started |
| OpenCode exit 9 | The secret guard does not work. Nothing ran. Write `Task <N>: stopped — secret guard (exit 9; <run>)`, quote stderr, then stop and ask the operator under condition 2. `<run>` is `first run`, or the `--session` and `--message-file` flags the command carried. Dispatch no other implementer, because Sonnet can run without any guard. Once the guard works, rerun per handling-reports.md |
| OpenCode exit 10 | The secret guard keeps a tracked `.npmrc` closed. Nothing ran. Write `Task <N>: npmrc closed (exit 10) — rerun`, then run the same runner command again as the same attempt, with the worktree path in the Bash command, no reset and no cleanup. When that line is already the task's latest ledger line, with no later `OpenCode pid:` line for the task, follow the exit 8 row instead, and say in the reason that `.npmrc` stayed closed with the path in the command |
| A question, before starting or mid-task | Let the implementer resume only once its question has a complete, plain answer and the context it was missing |

The `BASE` in that command is the commit captured before dispatch.
`HEAD~1` would not do: on a task with three commits, review would see only the last one.

**Red check.** With a `<workspace>/red-check.json`, and outside the design-doc lane, run this after each DONE or DONE_WITH_CONCERNS, before any review package:

```
python3 <abs>/scripts/red_check.py task --worktree <worktree> --base <BASE> --profile <workspace>/red-check.json [--exempt '<reason>']
```

- It judges every commit from the task's own `BASE` to `HEAD`. Give the call a timeout of 600 seconds.
- `--exempt` carries the reason of the plan's `**Test-first:** exempt` line or of your own `Ruling:` line. An implementer's claim never sets it.
- Write one ledger line per run, in one of these forms:

  ```
  Task <N>: red check proven at <head7> (<n> red, <m> born green)
  Task <N>: red check unchecked at <head7> (<n> red, <m> born green)
  Task <N>: red check failed: <reasons> at <head7> (<n> red, <m> born green)
  Task <N>: red check exempt at <head7> — <reason>
  Task <N>: red check error at <head7> — <message>
  ```

| Exit | Do |
|---|---|
| 0 | Go on to the review package |
| 1 | Send no review package. Open a check round, per [references/fix-loop.md](references/fix-loop.md) |
| 2, or no JSON | Repair the profile or the environment, then run the command again. After a second exit 2, follow the row for exit 3 |
| 3 | Go on to the review package. Tell the reviewer that nothing proved the red step |

### Step 3 — Task review

This review gates one task, or one batch. Breadth across the branch waits for the final review.

| Rule | Exception |
|---|---|
| Every task gets its task review | The design-doc lane. A batch gets one review for all its tasks |
| An open `scope` finding means the task is not accepted | None |
| The implementer's self-review counts as no substitute | None |

**Diff.** `bash scripts/review-package -C <worktree> --runs-dir <runtime>/plan-runs PLAN_FILE BASE HEAD` writes the diff to a file, and `review-change` gets that path.
The package's contents stay out of your context. You never call `review-change` without a diff file.

**Ranges.** Round 1 starts at `BASE`. Each later round starts at the head the round before it reviewed.
All rounds pass `BASE` too, as round 1's base, and `review-change` judges `pre-existing` against it.

| Input | Value |
|---|---|
| Worktree | The worktree path |
| Range base | `BASE` in round 1, the prior round's head later |
| Round 1's base | `BASE` |
| Head | The head SHA |
| Diff | The review-package file |
| Task | The same brief file, plus the report file. A batch passes every brief, plus its one report file |
| Success criteria | The task's success criteria |
| Global constraints | Those binding this task |
| Prior findings | Every finding already reported |
| Red check | The `born_green`, `changed_test_lines` and `not_run` lists of the last run, or the exemption with its reason, or "nothing proved the red step". With any of these, the table below too |
| Spec and plan | One-task plan only: the path of the spec the plan names, marked binding, and the plan path. With no reachable spec, the plan path alone |

The reviewer reads the global-constraints block most closely.
You fill that block from the plan's Global Constraints or the spec. Each binding requirement keeps its exact wording.
Cover exact values and formats. Cover stated relationships between components too, such as "same layout as X" or "matches Y".

Two things become `scope` findings in `review-change`: a change nobody requested, and a requirement nothing implements. In a one-task plan, also tell the reviewer: a spec requirement nothing implements is a `scope` finding.

Copy this table into the review input when the red check row holds something. An entry blocks nothing alone:

| Entry | Raise a finding when |
|---|---|
| Born-green test | It covers behaviour that the task adds, and no red test covers that behaviour. The code came first |
| Removed or changed test line | The edit weakens an assertion. An import or a cast that changed once the function existed is no finding, and neither is a test that a check round deleted and wrote again |
| Test file that did not run | The report gives no result for it |
| Exemption | The diff changes behaviour that a caller or a user can observe |

| Don't write into the reviewer prompt | Because |
|---|---|
| "check all uses", "run race tests if useful", or similar, without a reason specific to this task | Open-ended orders waste the review |
| A request to rerun tests the implementer ran on this code | The implementer's report already holds the test evidence |
| A verdict on a finding, or an order to let one pass | The reviewer raises a suspected false positive; you settle it in the loop |
| "do not flag", "don't treat X as a defect", "at most Minor", "the plan chose" | Each one pre-judges. If you are about to write one, stop. |

Items under "Cannot verify from diff" send you to [references/cannot-verify.md](references/cannot-verify.md) before the task can count as complete.

### Step 4 — Fix loop

The loop opens on any of these:

- a `scope` finding
- a Critical or Important finding without the `pre-existing` flag
- a "cannot verify" item that you confirmed as a real gap
- a red check that exits 1, before any review

The round cap, the stop at the cap and the per-round ledger line all live in [references/fix-loop.md](references/fix-loop.md).
Compaction can wipe them from memory at any point. Open that file before each round, later rounds included, and follow it.

### Step 5 — Complete the task

| Review outcome | Task complete? |
|---|---|
| Clean | Yes |
| Only `pre-existing` findings and Minor findings outside `scope` left | Yes |
| Skipped in the design-doc lane | Yes |
| An open `scope` finding, at any severity | No. A `scope` finding means the task is not done. |
| A Critical or Important finding neither fixed nor flagged `pre-existing` | No. Do not start the next task; at the cap the plan halts. |

Write the completion line in the same message as the task's other bookkeeping. A batch writes one per task, each with the same text. In that message, `TaskStop` the task's implementer, any fixer it had, and every background shell still running from the task. Then tick its todo and start the next task.

A `pre-existing` finding gets exactly one ledger line, `Task <N>: pre-existing: <one-liner>`.
You write it while adjudicating the round that first reports the finding.
Such a finding stays out of the fix loop and never gets a `minor (deferred)` line.

If `pre-existing` findings remain, append `, <P> pre-existing` to the completion line.
In that case "review clean" means nothing was found beyond them.

A task with a clean review gets this completion line:

```
Task <N>: complete (commits <base7>..<head7>, review clean)
```

When only Minor findings remain open, the line counts them:

```
Task <N>: complete (commits <base7>..<head7>, <K> minor deferred)
```

When the design-doc lane skipped review, the line says so:

```
Task <N>: complete (commits <base7>..<head7>, review skipped: design-doc lane)
```

Write the line with these two commands, both in one shell call. The script records the task's model, time, tokens and fix rounds in a file outside the workspace, and prints them as the end of the line:

```
metrics="$(python3 <abs>/scripts/task_metrics.py --run-dir <workspace> --task <N> --lane <lane> --out <runtime>/metrics/run-plan-tasks.jsonl)"
printf '\n%s%s\n' '<completion line>' "$metrics" >> <workspace>/progress.md
```

- `<lane>` is `code`, `design-doc` or `knowledge`.
- A batch runs the first command once, with every task number, as in `--task 3,4`. It repeats only the second one, once per task.
- When the script fails, the line goes in without that end. Carry on: never rerun the script, and never write a number by hand.

### Waiting on subagents

| Your state | Do |
|---|---|
| Ledger updates, the next review package or reports are waiting | Work through them; child results show up on their own |
| No local work left | Wait in stretches of 5–10 minutes, where the platform supports it |
| A stretch just ended | Post one status line naming the live children; chase any child that finished without a report |

Never poll on short timeouts, and never wait silently without a bound.
With bounded stretches, you notice a stuck or lost child within minutes.

### Plan end

| When | Do |
|---|---|
| The last task is complete | Follow [references/final-review.md](references/final-review.md): branch-wide review or its one-task skip, one fix wave at most, then the finish |
| Finishing outside the design-doc lane | The final review runs first, unless final-review.md's one-task skip applies |
| Pushing or opening a PR | Only on the operator's word, or in goal mode per final-review.md |
| Pushing to a remote | Follow any push or identity rule in the project `CLAUDE.md`; otherwise push to its own `origin`, unchanged |

## Model Selection

The routing section governs every model choice.

- The task's `**Implementer:**` mark picks the implementer: `opencode`, or `sonnet` when it says so or is missing. A design doc takes `opus`.
- The `opencode` implementer runs through `opencode_implement.py` and has its own rules in `route-subagents`.
- Each dispatch names its model. Leave it out and the subagent inherits the session's model.
- `review-change` chooses its own model for reviews.
- A single task escalates only as the routing section permits.

## Rationalizations

| Excuse | Fact |
|---|---|
| "The reviewer will always come up with more." | A later round sees only its own range and reports only what is new there. A finding on untouched code becomes a ledger line; the loop stays shut. |
| "All this reviewing just costs time." | Remove it and the loop turns out changes nobody verified. Review is what halts the loop and corrects its course, outside the design-doc lane. |
| "The ledger is bookkeeping overhead." | Skip it and compaction erases your progress; the recorded result was finished tasks sent out twice. |
| "The idle implementer costs nothing, and it may help later." | Nothing resumes it once its task is complete: the final fix wave dispatches a fresh fixer. It stays in the operator's task panel until stopped. |
| "The implementer's own reviewer is a free second check." | It doubles the review spend on one diff, and its verdict does not count. Only the task review gates; report the spawn as a defect. |
| "The prompt can say which part of the brief to ignore, or I can rebuild the brief." | The implementer and the reviewer read the brief as the requirement. Repair the fence and extract the brief again. |
| "Repairing the plan would force the gate to rerun." | The gate reruns only on resume. A wrong brief reaches the implementer now. |
