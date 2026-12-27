---
name: using-tl-relay
description: Use at the start of every conversation. It sets out how to find and use skills, and requires invoking a matching skill before ANY reply, clarifying questions included
---

<SUBAGENT-STOP>
This skill serves the main session. A subagent working one dispatched task stops reading here.
</SUBAGENT-STOP>

Invoke a skill when its "When" column below matches the work in front of you, and invoke any
skill the user names. A task that matches a row gets that skill even when the task looks small.

## Skills

| Skill | When |
|-------|------|
| `brainstorm` | Creative work lies ahead: a feature, a component, a behavior change, anything new. |
| `write-plan` | No code exists yet, and a spec or approved requirements for a change with several steps are available. The plan may start by reading the code. |
| `write-spike` | A design waits on one technical unknown that a timeboxed spike must answer first. |
| `write-postmortem` | An incident is over and needs its written record: impact, timeline, root cause, actions. |
| `write-tech-debt` | Fragile or legacy code needs a costed case for fixing it before anyone funds the work. |
| `write-load-test` | A service must prove it holds a traffic level, and no load plan or script exists yet. |
| `run-plan` | A plan is ready and its independent tasks go to subagents. |
| `route-subagents` | A subagent is about to be dispatched, or someone asks which model or effort delegated work gets. |
| `debug-issue` | The next fix for a bug, failing test or unexpected behavior is not proposed yet. |
| `explore-codebase` | The work needs code whose location is not yet known: callers, call paths, where a value is set, config sweeps across repositories. |
| `test-first` | A feature or bugfix lacks its test; no implementation goes first. |
| `review-change` | A merge is next, or a task or major feature is complete. |
| `review-requested-prs` | The operator asks to approve or review pull requests that request their review. |
| `tl-design` | Someone asks to start or continue a feature's design from its sources, asks where a design stands, or asks to sign a design gate. |
| `tl-implement` | Building or resuming a signed design's breakdown row as a pull request. |
| `verify-done` | A claim of complete, fixed or passing lacks a check you ran and read after the last change. |
| `verify-app` | A change to a service or web app has only passed tests, types and lint, and someone needs to know it behaves live. |
| `check-wiki` | Knowledge hub pages are expired, due soon or outdated, and their facts need a check against the code. |
| `unslop` | A draft for a human reader reads as machine-written, or a writer skill reaches its prose pass. |

## Workflow

1. Check the skills, then invoke each relevant one and any the user named.
2. When `TL_RELAY_LESSONS` is set, read `$TL_RELAY_LESSONS/<skill>.md` if it exists. A lesson replaces a default of that skill; the operator's word this session overrides it.
3. Announce the skill ("Using [skill] to [purpose]"), then follow the skill exactly.

Check the table when a new task starts and when the work changes kind, such as from reading code
to changing it. Reads and lookups inside work a skill already covers need no new check.

- One todo per checklist item; drop a skill that clearly does not fit.
- Before plan mode, invoke `brainstorm` unless the work was brainstormed.

When two or more skills apply, invoke the `using-tl-relay` skill and read its `reference.md` for their order.

To plan an approved change, invoke `write-plan` first, then `explore-codebase` for the reads.
When you invoke a skill, read its current version rather than working from memory of it.

## Precedence of instructions

1. Your user's instructions rank highest: your instruction files (user and project `CLAUDE.md`, `AGENTS.md`) when present, and direct requests.
2. Skills rank next.
3. Default behavior ranks last.
4. A skill's workflow and instructions stand until your human partner explicitly tells you to set them aside. Nothing else lifts them.
