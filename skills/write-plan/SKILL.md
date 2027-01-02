---
name: write-plan
description: Use when approved requirements describe a multi-step change and the implementation plan must exist before anyone touches code. Also use when the plan for an approved change starts with reading the existing code
---

# Write Plan

First message to the user: "write-plan: drafting the implementation plan for <topic>."

Task rules: [core.md](core.md). The plan rules in `core.md` bind every plan, including a plan `tl-implement` asks `write-plan` for, and every task in the plan follows them.

## Workflow

1. Scope. Ask: does this plan, alone, ship working, tested software? Every plan must. For a spec covering independent subsystems, offer one plan per subsystem. Brainstorming was the place to cut it into sub-project specs.
2. Write the file map (see "File map").
3. Write the header, then the tasks, from the templates under "Plan header" and "Task template".
4. Self-review the finished plan (see "Self-review"). Do it yourself. Dispatch no subagent.
5. Save the plan and hand it off (see "Save and hand-off").

## Reader

- **Knows:** the project language. From an exact interface and an exact test, writes idiomatic code.
- **Does not know:** the codebase or the spec.
- **Fills gaps by:** picking a sensible option wherever the plan leaves a choice.

So the plan supplies what this reader lacks:

- the files to touch
- names and signatures
- values the spec fixes
- the test that proves each task

Break the work into bite-sized tasks. Apply DRY, YAGNI, TDD and frequent commits.

## File map

The file map is a table: path | responsibility. It has one row per file the plan creates or changes, and one responsibility per row. It comes before any task. The table fixes the decomposition, and the tasks are cut from it.

| Rule | Reason |
|------|--------|
| Small files, each with one responsibility, a clear boundary and a defined interface, over large multi-purpose ones | The implementer holds a focused file in context and edits it more reliably |
| Files that change together sit together | They land in the same task |
| A feature's model, view and storage files sit together, grouped by the responsibility they share | The feature then lands in one task instead of one per layer |

Existing codebase: its patterns win. Restructuring a codebase of large files is not the plan's call. The plan may split an unwieldy file that the task already changes.

## Task sizing

| Keep apart when | Merge when |
|-----------------|------------|
| A reviewer could accept one task and reject the other | No reviewer could split the verdict between them, or one is setup, configuration, scaffolding or documentation for the other's deliverable |

Every task is self-contained and closes on a deliverable someone can test in isolation.

Shrink each task as far as it goes. Stop before a piece would lose its own red–green cycle or become too small to earn a fresh review.

## Step granularity

Steps follow the table: one action per row, each with its own check, in this order.

| Step | Action | You can check |
|------|--------|---------------|
| 1 | Red test | The new test exists and asserts the expected result. A new source file exists only as a stub, whose return value no new test expects |
| 2 | Red run | The test fails on its assertion, not on an import or a thrown error |
| 3 | Red commit | The commit holds the new tests, each existing test whose expected value changes, and any new stub. It changes no existing source file |
| 4 | Minimal code | The change adds only what the test needs |
| 5 | Green run | The run reports the tests passing |
| 6 | Code commit | The commit holds the code and no test |

An existing file gets no stub and no type declaration before the code step. The test reaches a new function or field there through a cast. For a function, it asserts first that the function exists.

An exempt task has four steps: run the existing tests, change the code, run them again, commit. "Test-first line" says which task is exempt.

## Plan header

Copy the block below to the top of the plan file and keep its section order. Fill each placeholder as the table after it says.

````markdown
---
type: Implementation Plan
status: draft
affects:
  - repo-name
---

# [Feature Title] Implementation Plan

> **For agentic workers:** Execute this plan task by task with the run-plan sub-skill (REQUIRED SUB-SKILL: Use run-plan). Track each step through its `- [ ]` checkbox.

**Goal:** [One sentence on what gets built]

**Architecture:** [Two or three sentences on the approach]

**Tech Stack:** [Key technologies and libraries]

**Spec:** [Path to the spec or design doc this plan implements]

## Global Constraints

- [One project-wide requirement per line, exact values from the spec]

## Review Focus

- [Input or condition, and the behaviour a reasonable person expects]

---
````

| Part | Rule |
|------|------|
| `status:` | Always `draft` in a new plan. `run-plan` sets `done` at Finish |
| `affects:` | Every repo the plan changes, each as one `  - ` item |
| H1 | The feature's name replaces the placeholder |
| `**Spec:**` | Executors read this doc and the plan together, and the plan argues from the spec |
| `## Global Constraints` | Holds version floors, dependency limits, naming and copy rules, platform requirements. Copy exact values from the spec. Each task inherits these lines |
| `## Review Focus` | Up to five entries, most likely first. Each names an input class or failure mode and the behaviour a reasonable person expects |

A Review Focus entry qualifies when all three hold:

- the spec implies the input;
- no task's tests exercise it;
- it ranks among the five likeliest to hurt a user.

An input the spec never names must still not break the software. The spec lists required behaviour, not every input.

Each entry's pinning test lands in the task that owns it, in that task's step style. Draft the whole section in a single sitting, spec open.

## Task template

`task-brief` in run-plan extracts each `### Task N:` section and puts the plan's `## Global Constraints` section above it. Keep the other labels and list prefixes exact as well, since they are the plan convention. Paths go in backticks. A `Modify:` path carries a `:<start>-<end>` line range.

`**Interfaces:**` holds two lines:

| Line | Lists | Because |
|------|-------|---------|
| `Consumes:` | Every symbol this task needs from earlier tasks (function, type, constant or property), each with its exact signature | The implementer reads only its own task |
| `Produces:` | Every symbol later tasks need from this task: exact name, parameter types, return type | Those implementers also read only their own task, so this block carries the neighbours' names and types |

Blocks inside a task run: heading, `**Files:**`, `**Interfaces:**`, `**Implementer:**`, `**Test-first:**` on an exempt task, steps. A four-backtick fence wraps the template so three-backtick code blocks fit inside.

````markdown
### Task N: [Task Title]

**Files:**
- Create: `src/slug.py`
- Modify: `src/__init__.py:2-2`
- Test: `tests/test_slugify.py`

**Interfaces:**
- Consumes: `normalize_whitespace(text: str) -> str` from Task 1
- Produces: `slugify(title: str) -> str`, lowercase words joined by hyphens

**Implementer:** opencode

- [ ] **Step 1: Add a test that fails, and a stub**

```python
from src.slug import slugify


def test_slugify_joins_words_with_hyphens():
    assert slugify("Hello  World") == "hello-world"
```

Stub in `src/slug.py`: `slugify(title: str) -> str` returns `""`.

- [ ] **Step 2: Run the test and see it fail**

Run: `python -m pytest tests/test_slugify.py::test_slugify_joins_words_with_hyphens -v`
Expected: FAIL with "AssertionError: assert '' == 'hello-world'"

- [ ] **Step 3: Commit the red test**

```bash
git add tests/test_slugify.py src/slug.py
git commit -m "test: add failing slugify test"
```

- [ ] **Step 4: Implement `slugify(title: str) -> str` in `src/slug.py`**

Pass the title through `normalize_whitespace`, lowercase it, then replace each space with a hyphen. Re-export it on line 2 of `src/__init__.py`: `from src.slug import slugify`.

- [ ] **Step 5: Run the test and see it pass**

Run: `python -m pytest tests/test_slugify.py::test_slugify_joins_words_with_hyphens -v`
Expected: PASS

- [ ] **Step 6: Commit the code**

```bash
git add src/slug.py src/__init__.py
git commit -m "feat: add slugify"
```
````

### Implementer line

The task's repo picks the default:

| Repo | Mark |
|---|---|
| Listed: in `implementers.opencode.repos` and in the plan's `affects:` | `**Implementer:** opencode` |
| Any other, or no `implementers.opencode` in the workspace config | `**Implementer:** sonnet`, no reason needed |

In a listed repo, every task a subagent builds carries the line, code and knowledge alike. There, Sonnet needs a reason from this table, written `**Implementer:** sonnet — <reason>`. No other reason counts, and the reasons apply to code tasks only: a knowledge task in a listed repo is always `opencode`.

| Reason | Holds when |
|---|---|
| `sensitive` | The changed lines implement, configure, remove or relax authentication, authorization, secret handling or payment, or are a schema or data migration. An existing guard applied unchanged to a new endpoint does not count. An order, price or ERP field is not payment code. |
| `workflow` | The task changes Temporal workflow code, activity options or worker registration. It also holds when the task adds or changes a lock, a transaction boundary or other concurrency control. A field edit inside an existing transaction does not count. |
| `coupled` | The task changes the behaviour of more than one use case, and no split leaves each part with its own passing test. A call-site edit does not count as a use case. |
| `open test` | The assertions depend on what the implementer finds, so the plan cannot write them. |
| `command` | The task must edit a file OpenCode denies: `.env`, `.env.*`, `*.pem`, `*.key`, `*.p8`, `*.p12`, `*.jks`, `*.keystore` or `.npmrc`. The same holds for `~/.ssh`, `~/.aws`, `~/.netrc`, `~/.docker/config.json` and `~/.config/gh/hosts.yml`. It also holds when OpenCode cannot run the commands that prove the task, and no command it can run proves the same assertions. OpenCode denies commands such as `gh`, `curl` or `env`, and passes no inherited variable beyond PATH, HOME and TMPDIR. |

A task without the line runs on Sonnet. A design-document task carries no `**Implementer:**` line. The design-doc lane of `route-subagents` picks its writer.

A step for the operator or the controller is not a task: it goes in a controller stage, with no mark.

Cut a code task this way:

- It is one use case, or one function or script behaviour. A use case is one endpoint, handler, job or command. A configuration or CI change that stands alone is its own task.
- It holds its tests and the code that unit runs through. A shared file, such as module wiring or a shared DTO, joins only for the lines that unit needs. All files sit in one repo.
- A task that changes a function's or script's behaviour lists each call site in its repo as a `Modify:` entry with its line range, in whatever module it sits.
- When a later task consumes an interface, `Produces:` carries its exact signature, in whatever module the consumer sits.
- A schema migration is its own task, before the slice that uses it. In a listed repo, its mark is `sonnet — sensitive`.

Cut a knowledge task this way:

- It writes pages in the repo's knowledge directory, generated or verified from code that already exists. Its only other file is `log.md`.
- One page is one task. Pages that must change together share one task. Pages change together when the lint fails, or a claim is wrong, until all of them change.
- Its proving command is the repo's knowledge lint.
- Its brief names each page, the pinned SHAs and the code to read. It carries no verdict on any claim: the knowledge lane in `route-subagents` builds the fact sheets at run time.
- A task that also changes code or tests is a code task, such as a sample payload file with its test. Split off each page that its test does not read.

### Test-first line

Ask of each code task: does it change behaviour that a caller or a user can observe? An exempt task carries this line, dash included:

`**Test-first:** exempt — pure rename, covered by tests/test_slugify.py`

| Answer | The task |
|---|---|
| No | Is exempt and carries the line after `**Implementer:**`. Examples are a refactor the existing tests cover, removal of unused code, generated files, types, wiring, and configuration in a source file |
| No, and it changes only documentation, tests, or configuration outside the source code | Carries no line |
| Yes | Carries no line and opens with the red test |

Judge the change itself, whatever name the request gives it. Split a task that holds both kinds.

## Step content

Judge a step by one question: can the implementer write exactly one reasonable thing from it? A step must be unambiguous, not complete. Include only what removes the ambiguity.

| Step type | Carries |
|-----------|---------|
| Verification | Shell command; the output that signals success |
| Test | Test name; assertions written as code; the spec's literal values |
| Code | Signature (name, parameters, return type); target file; values the spec pins. The implementer owns the body |

- **Code body:** Do the signature and its tests still allow more than one algorithm? Write the body. Does the spec dictate the exact text? Write it out. Otherwise leave the body to the implementer.
- **Approach hint:** at most one line, in place of a body. Add it only when a real choice remains, such as a library call or data structure.

Cross-task code: reference the owning task's Interfaces block instead of restating it.

A plan's content is the implementer's missing decisions. Two smells show a plan has drifted:

| Smell | Sign |
|-------|------|
| Transcript | The code already sits inside the plan: its text outgrows the code it stands for |
| Filler | A line decides nothing: "TBD", "handle edge cases", "add appropriate validation", "write tests for the above", or a type or function no task defines |

Self-review catches both.

## Self-review

- Spec requirement with no task → write the missing task.
- Any other problem → fix it in place.
- Fixes done → stop. Run no second review pass.
- Whole plan written → reopen the spec and run the checks below yourself, with no subagent.

1. **Spec coverage.** Every spec section and requirement points to a task. Write down any that do not.
2. **Step scan.** Ask of every step: does it yield exactly one reasonable implementation? Repair either failure. *Gap:* the step decides nothing. *Transcript:* the signature and tests already fix its body.
3. **Type consistency.** Later tasks reuse earlier types, method signatures and property names unchanged. Any drift between tasks is a bug. Example: Task 2 defines `fetch_invoice(id)` and Task 5 calls `get_invoice(id)`.
4. **Review Focus.** Find every input class or failure mode the spec implies without a task test. Enter the likeliest to hurt a user in `## Review Focus`, up to five. Add each one's test to its owning task. If you find none, leave the section empty. An empty section records that you checked.
5. **Proportion.** Trigger: the plan runs several times the spec's length, or code blocks fill most of it. That plan is a transcript. Remedy: shrink bodies to signatures, test names and assertions. Then recheck every step for ambiguity.

## Execution

`run-plan` implements the plan. Each task gets a fresh subagent. A fresh reviewer gates each task before the next one starts. A whole-branch review closes the run.

`route-subagents` assigns models to these roles. Name the roles in the plan. Never copy its table.

## Save and hand-off

Save path: `<runtime>/plans/YYYY-MM-DD-<slug>.md`, with `<runtime>` per [config.md](../using-tl-relay/config.md). The `CLAUDE.md` section "Skill output targets" overrides it. Where the user names another location, use theirs.

After self-review, write the extras file beside the plan: the saved path with `.md` replaced by `.extras.json`. `<skill dir>` is this skill's base directory as the session reports it. The page is written beside the plan too, with `.md` replaced by `.html`. That path is `<html path>`.

```json
{"flow": [{"en": "Parse"}, {"en": "Render"}, {"en": "Publish"}]}
```

`flow` holds 3 to 7 steps. Each step needs an `en` label. When `lang` is set, each step also needs a `<lang>` label.

`operator_language` comes from the workspace config. A value of `en` or `en-*`, in any case, means no translation: write the shape above. Otherwise set `"lang"` to the value, in hyphen form such as `pt-BR`, not `pt_BR`. Then translate the flow labels:

```json
{"lang": "<lang>", "flow": [{"en": "Parse", "<lang>": "…"}, {"en": "Render", "<lang>": "…"}, {"en": "Publish", "<lang>": "…"}], "translations": {"<hash>": "…"}}
```

Run `python3 <skill dir>/scripts/plan_html.py <saved path> --list-prose`, then translate every unit it prints. Put each translation in `"translations"`, keyed by its hash. Never translate code, commands, paths, identifiers or table cells.

Render with `python3 <skill dir>/scripts/plan_html.py <saved path>`. When it exits non-zero, fix the reported error and render again before the hand-off. Render again after every plan revision, such as gate fixes. When `lang` is set, run `--list-prose` again first and translate the new hashes. A revision that changes the tasks also refreshes `flow`.

**Render warning.** A render that exits 0 can still print a line that starts with `plan_html: task <N>: task-brief: warning:`. You check each warned task before the hand-off. This covers every render, a caller-gated revision included.

- **Check.** Run `bash <skill dir>/../run-plan/scripts/task-brief <saved path> <N> <scratch file>`. Compare that brief with the plan. Its `## Global Constraints` block must match the plan's Global Constraints section. After that block, the brief must match the task's section, end at the section's last line and hold nothing after it. The task's page card must hold one `step-title` entry for each section step, and no other.
- **Match.** When both checks hold, leave the plan as it is.
- **Mismatch.** Repair the plan yourself, even when a caller gates it. Add, lengthen, swap or remove only the markers of each wrong fence. Keep every content line inside its block. Render again, as after any plan revision. Then check each repaired task, each task the repair restores and each task still warned. A mismatch or a non-zero exit after a repair is a failed repair. The repair starts no second self-review. After a second failed repair of one task, report a failed plan with its fence and path, then stop.
- **Hand-off.** Hand off, or return the plan path, only when every checked task matches. Never leave a mismatch to the caller or to `run-plan`. Never edit the page by hand.

Publish the page as an Artifact only when the person asks. First check it in a browser at desktop and phone width, in light and dark themes.

When the invoking skill states that the caller gates the plan itself, skip the review message and the REQUIRED line below. Instead, return the saved plan path to the caller. The caller decides when `run-plan` starts. You save and self-review a plan the caller revises. You also render the page and name its path. Render it again on every revision pass.

Without such a caller, in [goal mode](../using-tl-relay/config.md#autonomy), skip the review message too. Say in one line where the plan is, then invoke `run-plan`, whose own plan gate reads it. A goal that nobody approved yet is no goal mode.

Otherwise, hand off after saving and self-review: post the link to your human partner with this message: "Ready for your review: `<saved path>` (page: `<html path>`). Does the plan capture what you want?" Implementation waits until they approve it.

Once the human approves: **REQUIRED SUB-SKILL:** `run-plan`.
