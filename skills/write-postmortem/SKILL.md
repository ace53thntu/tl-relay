---
name: write-postmortem
description: Use when an incident is over and needs a written record, such as an outage, a data defect, a degraded or silently broken flow, a postmortem, RCA or post-incident review. Also use when a ticket asks why something failed and for how long. An incident still in progress belongs to debugging first.
---

# Write a postmortem

One incident gets one page. The page is blameless: it names processes, gates and system behaviour, never a person.

## Inputs

Ask for any that is missing before writing: the impacted service, the UTC window (start, detection, mitigation, resolution), the customer impact, and the root-cause notes, logs, commits and ticket keys.

## Sections

The page has six sections, in this order.

### 1. Incident overview

- Impact: downtime, share of failed requests, affected users or orders, regions.
- Severity, with the criterion that placed the incident at that level. With no severity scale supplied, propose a level, mark it `proposed`, and name the impact fact that drives it. "Not assigned" is no severity.

### 2. Timeline (UTC)

- A table with the columns `Timestamp | Event | Detection or mitigation action`.
- One row per observable event, in the past tense, sourced from a log, alert, commit or message.

### 3. Root cause analysis

- Five whys, from the symptom to the systemic gap.
- Each why cites the code or log that confirms it. A why without evidence stays marked unverified, and is no root cause.

### 4. Fix and verification

- What changed, in which repository and commit.
- What proved the fix: the test, the query or the replayed traffic.

### 5. What went well and what went wrong

- Detection: whether an alert fired or a person noticed first.
- Mitigation: whether a runbook existed and gave a rollback path.

### 6. Action items

- A table with the columns `Action item | Type | Owner role | Target date | Ticket`. Type is preventative, detection or mitigation.
- With no ticket yet, the cell reads `ticket to file`, and the row drafts the ticket summary.

## Output

- Path: `<runtime>/plans/postmortems/YYYY-MM-DD-<slug>.md`, with `<runtime>` resolved per [config.md](../using-tl-relay/config.md). The `CLAUDE.md` section "Skill output targets" outranks that default.
- Frontmatter comes from `<knowledge_dir>/_templates/plan.md` when `knowledge_dir` is set and that file exists. Otherwise write it inline: `type: Postmortem`, `title`, `description`, `status` and `affects`. `affects` lists the repositories the fix touched.
- Add an entry to `plans/postmortems/index.md` beside the page only when the page sits under `knowledge_dir`. Its description string equals the page's `description` exactly. When `knowledge_dir` is unset, skip the entry and say so in one line.

## Writing rules

- **REQUIRED SUB-SKILL:** `technical-writing` for the prose and its Vale gate, then `unslop`.
- A claim about system behaviour cites a file, commit or ticket, read through `explore-codebase`.
- A number without a source reads `not measured`.

## Common mistakes

| Mistake | Fix |
|---|---|
| "Might have" in the root cause | Mark the hypothesis unverified |
| An action item without an owner role or a date | Add both |
| The page names who pushed the commit, even on request | Name the gate that let it through |
