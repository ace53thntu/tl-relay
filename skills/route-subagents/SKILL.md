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
| Code reviewer | `model: opus`, `effort: high`, per `review-change` | Reviews the diff; `review-change` owns rounds and findings |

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

## Implementer readiness and escalation

- A task is ready only when it names the files to touch, the change in each, and the command that proves it. A task short of that goes back to the planner.
- Escalate one task to `model: opus` when its change turns on business logic across repositories, or when Sonnet has failed it twice.
- Escalate that task, never the whole plan.
- An OpenCode task gets at most two OpenCode attempts. Then `fallback to sonnet` runs with the full Sonnet cap, never Opus directly.

## Stuck debugging

A debugging thread that loops twice without progress stops iterating in its own context. The planner gets the failing output, both sides of the suspected mismatch, and what was ruled out.

## Excuses and answers

| Excuse | Answer |
|---|---|
| "Docs are cheap, so Sonnet can write them." | No test catches a design-doc defect. The writer is Opus. |
| "Run code review on each page to be safe." | The design-doc lane runs no code review. The plan gate still runs. |
| "The plan is short, so skip the gate." | The gate runs before the first implementer on every plan. |
| "Sonnet is struggling, so move everything to Opus." | Escalate the task that failed twice. The rest keep their marks. |
| "Pin a model version for consistency." | The parameter takes a tier only. |
| "Keep it moving, dispatch the vague task." | A task without files, change and command goes back to the planner. |
| "The scout can say which claims are true." | The scout returns evidence. The synthesizer gives every verdict. |
| "No `opencode` mark, so OpenCode is out." | In a listed repo, the gate adds the missing mark. Without one, `run-plan` dispatches Sonnet. |
| "Sonnet is safer, and the mark is always allowed." | In a listed repo, `sonnet` needs a reason from the table. Review, two attempts and the fallback carry the risk. |
| "A call site sits in another module, so Sonnet." | A call site joins the task's `Modify:` entries. It never picks the model. |
| "Knowledge pages are docs, so the design-doc lane applies." | That lane lists design documents. A page built from code takes the knowledge lane. |
| "One more fix in this context will work." | Two loops end the thread. Hand the planner the whole picture. |
