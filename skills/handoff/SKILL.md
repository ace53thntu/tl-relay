---
name: handoff
description: Writes a file from which a fresh session continues the current work, with the next step, the repository state and the links it needs.
argument-hint: "[focus of the next session]"
disable-model-invocation: true
---

# Handoff

Write one document from which an agent with no memory of this session continues.

## Location

1. Find the workspace root per [config.md](../using-tl-relay/config.md), from the session's primary working directory, not the shell's current one.
2. Read the root's `CLAUDE.md` from disk: the copy the session loaded can be out of date or missing. Its "Skill output targets" section outranks the folder below, and its "Handoffs" section adds to the document.
3. Save to `<runtime>/handoffs/YYYY-MM-DD-HHmmss-<slug>-handoff.md`, with the time from `date`.

Always write a new file. Asked to update an earlier handoff, leave it as it is and tell the user that the new one replaces it.

## Document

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
<What is done, in progress and open. Per repository: path, branch, HEAD, uncommitted files, unpushed commits.>

## Suggested skills
<One line per skill: when the next session needs it.>

## Pick-up prompt
<The prompt from "Last message".>
```

- **Language line:** only when `operator_language` is set and not English.
- **Next step that waits on the user:** say what for, and tell the next agent not to start it.
- **Content that a file, commit or pull request holds:** link it, copy none of it.
- **Scratchpad files:** they disappear with the session. Copy each one the next session needs beside the handoff as `<the handoff's timestamp>-<slug>-<what it is>.<ext>`, and list the copy under "Read these".
- **Secrets and personal data:** leave them out of the handoff and each copied file, and say where to get them. For a copied file:
  - Clean the text first, then write only the clean version beside the handoff.
  - Put `<cut>` for each value, never `[REDACTED]`. A hook can show that mark for a value still raw in the file: replace that value too.
  - Search the whole file, even when the screen shows no mark: the hook does not know every secret.

## Last message

Name no copied file here: the handoff lists them. Give the handoff's absolute path, then this prompt in a fenced block:

```
Read <absolute path of the handoff> and continue from its "What the user asked for" section.
```
