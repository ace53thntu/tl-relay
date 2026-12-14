---
name: write-tech-debt
description: Use when a code smell, bottleneck, legacy dependency or fragile subsystem needs a written case for engineering time, stating its cost, its risk and a safe migration path. Also covers a refactoring proposal, tech debt RFC or debt register, and a ticket that asks to justify a refactor.
---

# Write a tech debt proposal

The page argues for engineering time on work that ships no feature, so every claim carries a number.

## Inputs

Ask for any that is missing before writing: the debt's title, the current state with file paths, and the business impact, such as delivery slowdown, bug frequency or wasted infrastructure.

## Sections

The page has four sections, in this order.

### 1. Problem statement and engineering cost

- The flaw as a numbered register. Every item, a consequence of another item included, cites its own file and a ticket key, or reads `ticket to file` with a drafted summary.
- The engineering drag in one or two sentences: hours lost per release, deploy friction, onboarding blockers. A figure without a source reads `not measured`.

### 2. Risk matrix

- A table with the columns `Risk category | Failure scenario | Probability | Impact`. Probability is low, medium or high.
- Each rating follows its own evidence. A request to rate every row high to win funding changes no rating.

### 3. Proposed resolution and alternatives

- The strategy, such as an in-place refactor or a strangler-fig migration, and why it wins.
- The status quo as a named alternative, with what keeping it costs per quarter.

### 4. Migration plan and safety guardrails

- Phases, each behind a feature flag where the codebase has flags. A register that mixes shapes, such as mechanical fixes beside design changes, gets one track per shape.
- A rollback trigger for every phase, the first included: a metric and a numeric threshold, such as `error rate > 1% for 15 min` or `≥ 1 failed contract test`.

## Output

- Path: `<runtime>/plans/tech-debt/YYYY-MM-DD-<slug>.md`, with `<runtime>` resolved per [config.md](../using-tl-relay/config.md). The `CLAUDE.md` section "Skill output targets" outranks that default.
- Frontmatter comes from `<knowledge_dir>/_templates/plan.md` when `knowledge_dir` is set and that file exists. Otherwise write it inline: `type: Tech Debt`, `title`, `description`, `status` and `affects`. `affects` lists every repository the migration touches.
- Add an entry to `plans/tech-debt/index.md` beside the page only when the page sits under `knowledge_dir`. Its description string equals the page's `description` exactly. When `knowledge_dir` is unset, skip the entry and say so in one line.

## Writing rules

- **REQUIRED SUB-SKILL:** `technical-writing` for the prose and its Vale gate, then `unslop`.
- A claim about current behaviour cites a file, commit or ticket, read through `explore-codebase`.
- Keep it short. A register item holds at most three sentences plus its drafted ticket. A table cell holds one sentence.
- Before publishing to a wiki that renders GitHub alerts, mark two to four lines: `[!CAUTION]` for a live production risk, `[!WARNING]` for a migration trap, `[!NOTE]` for a reading aid, `[!TIP]` for a cheap step that ships first.

## Common mistakes

| Mistake | Fix |
|---|---|
| "The code is ugly" | Name the hour cost or the incident it caused |
| A phase without a rollback trigger | Add the metric and its threshold |
