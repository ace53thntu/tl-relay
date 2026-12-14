---
name: write-spike
description: Use when a design is blocked on one technical unknown, such as feasibility, a library or tool choice, capacity or throughput, and the team wants a timeboxed spike or proof of concept with measured criteria before committing. Also use when a ticket is labelled spike or PoC, or someone asks for a spike write-up.
---

# Write a spike

A spike answers one question inside a fixed timebox. Its deliverable is the answer, written where the next design finds it. Any code it produces is disposable.

## Inputs

Collect three facts before the first line:

- the question or hypothesis
- the timebox, in days or sprints
- the options under comparison

Ask for any that is missing before writing.

## Sections

The page has four sections, in this order.

### 1. Objective and hypothesis

- The uncertainty, in one sentence.
- The timebox.
- Done criteria: checkable conditions that end the spike, whichever way the answer falls. "We understand it better" is no criterion; a measurement or a working call is.

### 2. Evaluation matrix

- A table with one row per evaluation vector and one column per option.
- Pick only vectors a decision depends on, such as throughput, latency, operating cost or licence.
- Each cell holds a measurement and how it was taken. A cell without one reads `not measured`. No cell holds an adjective or an estimate.

### 3. Proof of concept scope

- The shortest path to each measurement.
- Non-goals: what the spike will not build, named so nobody grows it into a product.

### 4. Recommendation

- Empty while the timebox runs. The page stays `status: draft` until then.
- Afterwards: findings, the decision, next steps, and where the throwaway code sits until deletion.

## Output

- Path: `<runtime>/plans/spikes/YYYY-MM-DD-<slug>.md`, with `<runtime>` resolved per [config.md](../using-tl-relay/config.md). The `CLAUDE.md` section "Skill output targets" outranks that default.
- Frontmatter comes from `<knowledge_dir>/_templates/plan.md` when `knowledge_dir` is set and that file exists. Otherwise write it inline: `type: Spike`, `title`, `description`, `status: draft` and `affects`. `affects` is usually empty, because a spike ships no repo code.
- Add an entry to `plans/spikes/index.md` beside the page only when the page sits under `knowledge_dir`. Its description string equals the page's `description` exactly. When `knowledge_dir` is unset, skip the entry and say so in one line.

## Writing rules

- **REQUIRED SUB-SKILL:** `technical-writing` for the prose and its Vale gate, then `unslop`.
- A claim about current behaviour cites a file, a commit or a ticket. Read the code through `explore-codebase` first.
- A number without a source reads `not measured`.

## Common mistakes

| Mistake | Fix |
|---|---|
| The spike keeps its proof-of-concept code | Delete it once the answer is written; keeping code is a new request |
| A vector no decision depends on fills the matrix | Drop it |
| The recommendation is filled before the timebox ends | Leave it empty and keep `status: draft` |
