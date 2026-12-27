---
name: check-wiki
description: Use when the operator asks to check, re-verify or refresh knowledge hub pages that are expired, due soon or outdated against the code they describe, or asks which wiki facts still hold. Also use when the operator answers a question that holds a page back. Not for the style or structure of a page, nor for a question about the code alone.
---

# Check wiki

Paths follow [config.md](../using-tl-relay/config.md). The hub is `knowledge_dir`; when unset, say so and stop. `<held>` is `<runtime>/wiki-check/held.txt`: pages that wait for a person, each line `<page or pattern> <date> <reason>`.

The hub's own `CLAUDE.md` and `wiki/index.md` decide the page format, log verbs, dates and git routine. When they give no interval, keep the one between `generated.at` and `stale_after`. The knowledge lane of `route-subagents` does not apply.

## 1. Pick

1. Fetch the hub. Create a worktree on branch `wiki-check-<YYYY-MM-DD>` from `origin/main`. Run the hub's lint for a baseline.
2. Run `python3 <skill dir>/scripts/pick.py <worktree> <held> <count>`. Without a count in the request, use 5.
3. Take the `check` lines, or the pages the operator names. Leave a `pending` page: an unmerged batch changes it.

## 2. Check

Fetch a repository before you first read it. Read code with `git show origin/<default branch>:<path>`, never from a checkout. A design document proves what was decided, not what the code does today.

Settle every claim, then give the page one result:

| Result | When | Page | `<held>` |
|---|---|---|---|
| Verified | Every claim holds | `verified` entry with `by: agent/<model id>`, new `stale_after` | — |
| Corrected | A claim was wrong, and now every claim holds | The fix and its source, then as Verified | — |
| Corrected, held | A claim was wrong, and another needs a person | The fix and its source only | Add a line |
| Held | No claim was wrong, and one needs a person | Unchanged | Add a line |

A claim needs a person when only a login, a console or a decision settles it. Add one line per changed page to `wiki/log.md`. For a corrected, held page the line names what nobody checked.

## 3. Second reader

Commit, then dispatch one fresh subagent on `model: opus`, `effort: high`. Give it the worktree, the source repositories and this task, without your conclusions:

> Read `git diff origin/main...HEAD`. For each new or changed sentence, open the code at the remote default branch. Report each sentence that is wrong, or that drops a condition: a default that a caller can override, a country or environment exception, a declared range against a resolved version. Also report a page with a `verified` entry that holds a claim the code cannot prove. Give `path:line` for each. Change nothing.

Judge each finding on its evidence, fix the page and commit. Send the same reader the diff of those fixes once. Without subagents, do both reads yourself and say so.

## 4. Report

Run the lint again and compare. Push only on the operator's word. Report:

- a table: page, result, change, evidence as `path:line`
- the second reader's findings
- one question per newly held page
- pending pages and their branches, code defects, the worktree, the commit

When the operator answers a held question, correct the page, remove its line from `<held>` and check the page again.
