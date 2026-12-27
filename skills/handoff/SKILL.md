---
name: handoff
description: Writes a file from which a fresh session continues the current work, with the next step, the repository state and the links it needs.
argument-hint: "[focus of the next session]"
disable-model-invocation: true
---

# Handoff

Write one document that lets an agent with no memory of this session continue its work.

## Location

1. Find the workspace root per [config.md](../using-tl-relay/config.md). Start from the session's primary working directory, not from the shell's current one.
2. Read the root's `CLAUDE.md` from disk, even when the session already loaded one. That copy can be out of date, and a worktree elsewhere never loaded it.
3. Save to `<runtime>/handoffs/YYYY-MM-DD-HHmmss-<slug>-handoff.md`, with the time from `date`. The `CLAUDE.md` section "Skill output targets" outranks that folder.

Always write a new file. When the user asks for an update of an earlier handoff, leave that file as it is, and tell the user that the new one replaces it.

## Document

Follow the `CLAUDE.md` section "Handoffs" when there is one. It adds to this shape:

```markdown
# Handoff: <the work>

- Written: <date and time>
- Root: <absolute path of the workspace root>
- Repositories: <names>
- Reply to the user in <language>.

## What the user asked for
<The goal, then the exact next step.>

## Read these, do not re-derive them
<One path or URL per line, each with what it holds.>

## State
<What is done, in progress and open. For each repository: path, branch, HEAD, uncommitted files, unpushed commits.>

## Suggested skills
<One line per skill, on when the next session needs it.>

## Pick-up prompt
<The prompt from "Last message".>
```

- **Language line:** write it when `operator_language` is set and is not English.
- **Next step that waits on the user:** say what it waits for, and tell the next agent not to start it.
- **Content that a file, commit or pull request holds:** link it, and copy none of it.
- **Scratchpad files:** they disappear with the session. Copy each one the next session needs into the handoff's folder. Name it `<the handoff's timestamp>-<slug>-<what it is>.<ext>`, and list the copy under "Read these, do not re-derive them".
- **Secrets and personal data:** leave them out of the handoff and of each copied file, and say where to get them. For a copied file:
  - Clean the text first, then write only the clean version into the handoff's folder.
  - Put `<removed>` in place of each value, never `[REDACTED]`. A hook can show `[REDACTED]` for a value that is still raw in the file, so replace that value too.
  - Search the whole file, even when the screen shows no `[REDACTED]`. Such a hook does not know every secret.

## Last message

Name no copied file in the last message: the handoff lists them. Give the handoff's absolute path, then this prompt in a fenced block:

```
Read <absolute path of the handoff> and continue from its "What the user asked for" section.
```
