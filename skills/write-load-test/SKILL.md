---
name: write-load-test
description: Use when an API, queue consumer or subsystem needs a load, performance, stress, soak or spike test planned with numeric pass and fail gates before it runs, or when someone asks whether a service holds under expected traffic and no load script exists for it yet.
---

# Write a load test plan

The plan ends in a runnable script. Use the load tool the repository already uses, found through `explore-codebase`. With none, use k6. The target is never production, whoever asks and whatever was done before.

## Inputs

Ask for any that is missing before writing: the service and endpoints, the SLA (target rate, p95 and p99 limits, error ceiling), the scenarios wanted, and a non-production environment.

## Sections

The page has five sections, in this order.

### 1. Objectives and SLA gates

- A table with the columns `Metric | Target | Hard failure limit (abort)`. Every cell, `dropped_iterations` included, is a number with its origin: the SLA, a current reading from monitoring, or `proposed`. A gate without a source gets a proposed number, never `not measured`.

### 2. Profiles and load stages

- Each profile states ramp-up, hold, ramp-down, and virtual users or arrival rate.
- With no scenarios named, plan all four. Derive each from the one target rate, without asking what a standard profile means:
  - `load` holds the target for 15 minutes or more.
  - `stress` steps to 1.5–2× the target, each step held until it settles.
  - `spike` jumps from a low base to about 2× the target, then judges recovery against that base.
  - `soak` holds the target itself for hours, reported in time windows so drift shows.
- Judge only the hold window. Report `dropped_iterations`; above 0, the load generator set the ceiling.

### 3. Bottleneck inspection points

- One inspection point per component, such as database CPU, connection pool, cache pool or queue lag, each with its metric name. A soak adds memory and connection count.

### 4. Executable script

- A complete script with stages or scenarios, one threshold line per gate row in section 1, and checks on the response shape.
- Its path in the repository and the command that runs it. When a harness already covers the endpoint, reuse it, and list each threshold line to change. Never loosen the gate table to match a script.

### 5. Execution checklist and abort triggers

- Before the run: data seed, third-party mocks, environment check.
- During the run: each metric and value that stops it.

## Output

- Path: `<runtime>/plans/load-tests/YYYY-MM-DD-<slug>.md`, with `<runtime>` resolved per [config.md](../using-tl-relay/config.md). The `CLAUDE.md` section "Skill output targets" outranks that default.
- Frontmatter comes from `<knowledge_dir>/_templates/plan.md` when `knowledge_dir` is set and that file exists. Otherwise write it inline: `type: Load Test`, `title`, `description`, `status` and `affects`. `affects` lists the repository that gains the script.
- Add an entry to `plans/load-tests/index.md` beside the page only when the page sits under `knowledge_dir`. Its description string equals the page's `description` exactly. When `knowledge_dir` is unset, skip the entry and say so in one line.

## Writing rules

- **REQUIRED SUB-SKILL:** `technical-writing` for the prose and its Vale gate, then `unslop`.
- A reading without a source reads `not measured`.
