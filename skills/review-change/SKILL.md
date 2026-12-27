---
name: review-change
description: Use after finishing a task or a major feature, and before a merge, to check the work against its requirements
---

# Review change

This skill wraps the built-in `/code-review`. It reviews no code itself. A fresh Opus subagent runs `/code-review` on one commit range, and the main loop adjudicates what comes back.

When `/code-review` is unavailable, as in Cursor or Codex, the reviewer subagent reads the diff file and reviews the range itself against the same finding rules and return contract. With no subagent tool, the main session does that review.

This skill is the authority for review rounds and findings. `route-subagents` assigns the reviewer its model.

Review early and often.

## When to run

Work in the design-doc lane of `route-subagents` skips code review. There, the required rows below do not apply.

| Moment | Required? | Why |
|--------|-----------|-----|
| Before a refactor | Optional | It sets a baseline. |
| After a complex bug fix | Optional | A second look catches what the fix disturbed. |
| When you are stuck | Optional | A fresh view breaks the loop. |
| After each `run-plan` task | Required | The reviewer checks each task before the next builds on it. |
| After a major feature | Required | The reviewer checks the whole feature against its requirements. |
| Before a merge to main | Required | Nothing reaches main unreviewed. |

## Exceptions

Each case below overrides the required rows above and the "Never" table.

- **The operator says to skip the review of this change.** Go on without it, and state in the report that no review ran. A deadline, "merge it" or "looks good" does not mention the review, so it is no skip.
- **Production is broken, the operator wants the revert in, and the revert has no hand edits.** Put it on main at once. Then dispatch its review, with the commit before the revert as the base. Report that the revert went in before its review. A new fix, or a revert with conflicts resolved by hand, waits for its review.

## Effort

`<effort>` is the value of the first row that fits.

| Review | `<effort>` |
|--------|------------|
| The range from the round 1 base to this head changes authentication, authorization, payment, a database migration or Temporal code | `high` |
| One `run-plan` code task or batch, in a plan with two or more tasks | `medium` |
| Any other review, such as a knowledge page, the whole branch before a merge or the task of a one-task plan | `high` |

## Inputs

Build the reviewer's context from these inputs only. Never pass the session history. Never pass the implementer's transcript.

| Input | Value | Source |
|-------|-------|--------|
| Worktree path | The checkout under review. The reviewer names it in every git command. | The session. |
| Range | A base SHA and a head SHA. | Round 1: round 1 base. Later rounds: the previous round's HEAD, unless the default branch was merged in or the branch was rebased since. Head: this round's HEAD. |
| Round 1 base | `git -C <worktree path> merge-base HEAD "$(git -C <worktree path> symbolic-ref --short refs/remotes/origin/HEAD)"`. If origin/HEAD is unset, run `git -C <worktree path> remote set-head origin --auto` once, then rerun. Under `run-plan`, per task: the commit the task started from. | Git. |
| Later rounds | Base is the previous round's HEAD. Round 1's base travels along every round, until the next row replaces it. | The round record. |
| Later round after the default branch was merged in, or after a rebase | Run the round 1 base command again. Its result is this round's base and the new round 1 base. The range then holds the whole branch again, without other people's merged commits. | Git. |
| Diff file | The diff of the range, for example the output of `scripts/review-package` from `run-plan`. | `run-plan`, or a diff you write. |
| Task brief | The task text, plus its report file when one exists. | The plan. |
| Success criteria | What "done" is checked against. | The plan or spec. |
| Binding constraints | The plan's Global Constraints or the spec requirements, copied verbatim. | The plan or spec. |
| Spec and plan | Optional. The absolute path of the spec, marked binding, and of the plan. With no spec, the plan's absolute path alone. | The caller, where its own rules say to pass them. |
| Findings already reported | Round 1: none. Round N: every finding from rounds 1 to N-1. | The round record. |

The reviewer judges `pre-existing` against round 1's base. A defect added in an earlier round is therefore never `pre-existing`.

## Procedure

1. Record the head SHA this round reviews. It becomes the next round's range base.
2. Dispatch a fresh `Agent` with `model: opus` and `effort: <effort>`. Its prompt holds:
   - every input from the table above;
   - an instruction to report a change the task did not ask for as a finding in category `scope`;
   - an instruction to report a task requirement with no matching change as a finding in category `scope`;
   - when the inputs hold a spec, an instruction to report an unmet spec requirement as a `scope` finding;
   - the full text of [core.md](core.md) as the finding rules, followed by the severity map below.
3. The subagent invokes the Skill tool with skill `code-review` and args `<effort> <worktree path> range <base>..<head> --max-findings default`. It also reads the diff file.
   - When `/code-review` is unavailable, the subagent skips the invocation and reviews the diff file itself against [core.md](core.md) and the return contract. With no subagent tool, the main session does this.
   - If `/code-review` has not yet notified completion, the subagent waits. The review runs as a forked background task.
   - At `medium` and `high`, `/code-review` caps a run at 10 findings by default. A `--max-findings default` run that returns 10 or more has returned its finding cap.
   - If the review returned its finding cap, the subagent invokes `code-review` again with args `<effort> <worktree path> range <base>..<head> --max-findings all`, waits for it, and reports every finding from both runs.
   - If that rerun fails, the subagent reports the first run's findings and adds `findings may be capped — rerun failed` to Cannot verify.
   - The subagent never edits the worktree.
4. The subagent returns the contract below.
5. The main loop adjudicates every round.
6. The review runs at most three rounds. A rerun of a round whose findings were capped replaces that round and adds none.

Severity map: Critical and Important are blocking. Minor is minor. A finding may also be pre-existing; a pre-existing one keeps that severity and does not block. [core.md](core.md) defines blocking, minor and `pre-existing`.

## Return contract

| Field | Required content |
|-------|------------------|
| Verdict | APPROVED or CHANGES REQUESTED. Findings that are only `pre-existing` never yield CHANGES REQUESTED. |
| New findings | New ones only, grouped by category (`scope` included). Each names a severity (Critical, Important or Minor) and a `file:line`. |
| Flags | `plan-mandated` when the plan text requires the flagged behavior. `pre-existing` per [core.md](core.md), judged against round 1's base. |
| Cannot verify from diff | Requirements that sit in unchanged code or span several tasks. |
| Earlier findings | Each one marked ADDRESSED or NOT ADDRESSED, with evidence. |
| Finding counts | The number of findings each `/code-review` run returned, or `no run`. |

## Adjudication and cap

| Finding | Main loop does |
|---------|----------------|
| Critical or Important, not `pre-existing` | Gets it fixed before proceeding. |
| Minor | Notes it. |
| `pre-existing` | Lists it in the report to the operator. |
| Wrong | Answers with the code or test that disproves it, then the technical reason. Asks the reviewer to clarify where the finding is unclear. |
| Cannot verify from diff | Follows the caller's own rule for these items when it has one. Otherwise checks each item against the code. A confirmed gap becomes a `scope` finding, and the other rows apply. Reports an item about capped findings to the operator and waits. |
| Any fix | Covers every instance of the same pattern in the files the change touches. |
| Same pattern outside those files | Reports it. Does not fix it. |
| Open findings after round 3 | Stops, reports them to the operator, and waits. A rerun of a capped round 3 is still round 3. |
| A first `/code-review` count of 10 or more, with no second count | Treats it as an item about capped findings under Cannot verify from diff. |

## Never

| Don't | Do instead |
|-------|------------|
| Treat a small-looking change as exempt. | Run the review anyway. |
| Skip review outside the design-doc lane of `route-subagents` when no exception applies. | Review every task, feature and merge outside that lane. |
| Ignore a Critical finding. | Get it fixed, unless it is `pre-existing`; then list it. |
| An Important finding, not `pre-existing`, is still open as you move on. | Get it fixed first. |
| Argue against valid technical feedback. | Accept it, then act on it by its row in the findings table. |
| Let the reviewer edit the worktree. | Keep the reviewer read-only. |
