---
name: route-subagents
description: Use before dispatching any subagent, and whenever someone asks which model tier or effort delegated work should get. Also use when deciding whether a design document skips code review, who scouts, judges, drafts and checks docs pages derived from existing source, whether a task is concrete enough for an implementer, whether a failing task moves to a stronger model, or what to do after two fix attempts made no progress.
---

# Route subagents

The main session plans and adjudicates. Subagents type, and every dispatch names its model.

## Roles in the code lane

| Role | Dispatch | Does |
|---|---|---|
| Scout | per `explore-codebase` | Sweeps files the code index does not hold |
| Planner and controller | the main session | Reads the code, finds the mismatch, writes the plan and each task prompt |
| Plan gate | `model: opus`, `effort: high` | Reads the plan before the first implementer |
| OpenCode implementer | `.tl-relay/config.yaml` `implementers.opencode.model` | Default in a listed repo: one `**Implementer:** opencode` task per `opencode_implement.py` run |
| Sonnet implementer | `model: sonnet`, `effort: medium` | One task marked `sonnet` or without a mark per subagent, or one batch of plain-`sonnet` or unmarked tasks per `batching.md` in `run-plan` |
| Opus implementer | `model: opus`, `effort: medium` | One task that the escalation rules or the operator move to Opus |
| Investigator | `model: opus`, `effort: high` | Finds a cause, changes nothing, and returns the cause with `path:line` evidence. A question about where code is or what it holds goes to a Scout |
| Code reviewer | `model: opus`, `effort: medium` or `high` per the Effort table in `review-change` | Reviews the diff; `review-change` owns rounds and findings |

## Model parameter

- The tier-only rule covers Claude `model:` dispatches. The OpenCode model comes from the config key, as `provider/model#variant`.
- `model:` takes `opus`, `sonnet`, `haiku` or `fable`. Name the tier, never a version.
- Use `fable` only when the user names it in the request.
- Set `effort` only where a row above sets it.

## Code index line

Before each dispatch, look for a `.codegraph/` directory in the checkout the subagent reads and in every parent directory. When one exists, the prompt of a subagent that reads that code carries this line. `<dir>` is the directory that holds `.codegraph/`.

> Code index: `<dir>`. Look up symbols, callers and call paths with `codegraph_explore` (`projectPath: <dir>`) or `codegraph explore -p <dir> "<names>"`, before any grep or Read.

A checkout with no index above it, such as a worktree elsewhere, gets no line.

## Design-doc lane

It applies when the deliverable is an HLD, HLA, LLD, spec, spike, tech-debt proposal, postmortem or load-test plan.

- The writer runs on `model: opus`, one task per subagent under `run-plan`.
- No code review runs.
- The plan gate still runs.

## Knowledge lane

It applies when the deliverable is a page in a repository's knowledge directory, generated or verified from code that already exists. A design document never takes it.

One page is one task. Pages that must change together share one task, with one fact sheet per page. A task that also changes code or tests takes the code lane. The roles run in this order:

| Step | Role | Dispatch | Returns |
|---|---|---|---|
| 1 | Scout | `model: haiku`, one question each | `path:line` hits or a value table, from the code index first; no verdict on any claim |
| 2 | Synthesizer | `model: opus`, one per page | The fact sheet: each claim, its verdict and its `path:line` evidence |
| 3 | Writer | `implementers.opencode.model` | The task's pages, each written from its fact sheet alone. The controller puts every fact sheet, in full, in the `--context-file`, or gives a Sonnet writer their paths. The code the brief names is for the Scouts |
| 4 | Reviewer | `model: opus`, `effort: high` | Findings on the page against the fact sheet and the code |

- The main session adjudicates only a dispute between the fact sheet and the reviewer.
- Without `implementers.opencode`, or with the repository outside its `repos` list, the writer is `model: sonnet`, `effort: medium`.
- After two failed OpenCode attempts, the writer is `model: sonnet`, `effort: medium`, with the same fact sheet. It is never Opus.
- The plan gate still runs.

## Plan gate

Before the first implementer, a fresh subagent reads the plan. It reports contradictions, missing steps, and steps that depend on something the plan never builds. The main session adjudicates each finding.

The gate checks every `**Implementer:**` mark both ways, against "Implementer line" in `write-plan`. A listed repo is in `implementers.opencode.repos` and in the plan's `affects:`. Each of these is a finding:

- An `**Implementer:**` line on a design-document task. The line is removed, and no rule below applies to that task.
- In a listed repo, `sonnet` on a knowledge task, or on a code task with no reason, with a reason outside the table, or with a reason that does not hold. The mark becomes `sonnet — <reason>` when a table reason holds for a code task, else `**Implementer:** opencode`.
- In a listed repo, `**Implementer:** opencode` on a code task where a reason holds. The mark becomes `sonnet — <reason>`.
- A missing line on a code or knowledge task in a listed repo. The line gets the mark the two rules above give.
- A task that changes a repo missing from the plan's `affects:`. The repo is added to `affects:`, then the rules above apply.
- `**Implementer:** opencode` outside a listed repo. The mark becomes `sonnet`.

The gate also checks each code task against "Test-first line" in `write-plan`, in every repo. One question decides: does the task change behaviour that a caller or a user can observe? Each of these is a finding:

- An exempt `**Test-first:**` line on a task that changes such behaviour, even when most of the task is a refactor. The line goes and the task opens with a red test, or the task is split.
- No `**Test-first:**` line on a task that changes source code and no such behaviour. The line is added, with its reason. A task that changes only documentation, tests, or configuration outside the source code needs no line.

## Implementer readiness and escalation

- A task is ready only when it names the files to touch, the change in each, and the command that proves it. A task short of that goes back to the planner.
- Escalate one task to an Opus implementer when its change turns on business logic across repositories, or when Sonnet has failed it twice.
- A Sonnet run that the environment stopped, such as a full disk or a registry outage, is no failure of the task. Repair the environment and dispatch Sonnet again. A fault that the task's own change caused counts. `run-plan` counts OpenCode attempts.
- Escalate that task, never the whole plan.
- An OpenCode task gets at most two OpenCode attempts. Then `fallback to sonnet` runs with the full Sonnet cap, never Opus directly.

## Stuck debugging

A debugging thread that loops twice without progress stops iterating in its own context. The next reader gets the failing output, both sides of the suspected mismatch, and what was ruled out:

- A stuck subagent hands them to the main session.
- A stuck main session hands them to a fresh Investigator, and tries no further fix until it returns. It keeps an idea that has no evidence out of the prompt, and compares that idea with the returned cause. An observation goes in, even an unexplained one.

## Exceptions

Each case below overrides the sections above.

- **The operator names the model for a task.** Use that model for that task only. The plan gate reports no finding on a mark the operator chose. "This one is hard" or "keep it cheap" names no model.
- **The operator says to skip the plan gate.** Start without it, and report that no gate ran. "I approve the plan" or "start now" does not mention the gate, so it is no skip.
- **The operator asks for a review of a design document.** Dispatch a fresh reviewer on `model: opus`, `effort: high`. The design-doc lane leaves out only a review that nobody asked for.
- **The operator asks for an edit of a few words or one value, no plan holds it, and you know the exact new text.** Make the edit yourself, on a knowledge page too. For a value, you have read its source in the code. No lane and no gate applies.
- **You have no tool that dispatches subagents.** Do each role yourself, in order, and report that no subagent ran.
- **New evidence shows the cause after two failed fixes.** A log line or a trace that names the faulty line is progress. Make that fix in this context. A new idea without such evidence is no progress.
