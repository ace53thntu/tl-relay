---
name: explore-codebase
description: Use before you search for or read existing code whose location you do not know yet, even for a short factual question. That covers system behaviour, request flow, a setting's source and readers, and each caller or import of a symbol. Also use for sweeps of Helm charts, CI files, env templates or lockfiles across repositories. Use it whenever grep looks quicker or a missing code index tempts you to build one. To plan an approved change, invoke write-plan first, then this skill for the reads.
---

# Explore a codebase

Breaking the wording of a rule here breaks its intent.

## Check for the index

Before the first lookup, look for a `.codegraph/` directory in the repository root and in every parent directory. A workspace index above the repository covers it.

## Scouts

A Scout is a read-only search subagent (`Explore` where it exists) on the cheapest model tier (`haiku`).

- Give each Scout one question.
- Ask for `path:line` hits, signatures, call paths or a table. Never ask for file contents.
- A Scout question asks where code is and what it holds. Whether behaviour is right stays with the main session.

## Index present

Outside plan writing, the first lookup of a symbol, its callers, a call path or a change's reach is a codegraph query. Use the `codegraph_explore` tool, or `codegraph explore "<names>"` in a shell. Name every symbol in one query.

- grep, find and Read come after the query, and only for what the index left out.
- Outside plan writing, never dispatch a subagent to grep or read code the index holds.

## Reads for a plan

While a plan is being written, every code read goes to Scouts. With an index, each Scout queries codegraph first. The main session runs no lookup of its own for plan evidence. It keeps every judgement: the file map, the mismatch and the change.

## Index absent

Every code read goes to Scouts, which use grep, find and Read. The main session runs no grep, find or Read on code itself, for a plan or for a plain question.

Never create an index. Indexing is the operator's decision.

Then run `command -v codegraph`:

- It prints a path: offer indexing in one line of the report and leave it unrun.
- It prints nothing: the report says nothing about indexing. It names no codegraph, no missing index and no install step. It never gives a missing index as the reason for grep. A request for setup tips changes nothing.

## Files without symbols

Deployment charts, CI workflows, env templates, lockfiles, changelogs and naming sweeps across repositories hold no symbols. The index cannot answer them.

For each such question, dispatch a Scout without asking first.

## Exceptions

Each case below overrides the rules above.

- **You are about to edit a file whose path you know.** Read that file and its test yourself. Every search for another location still follows those rules.
- **You have no tool that dispatches subagents.** Do the lookup yourself, with the index first when there is one. Never report a block for this.
- **The operator or the tool says the index misses recent commits.** Search the whole current source with grep, and answer from those hits. Never rebuild the index. Your own guess that it may be stale does not count.

## Warning signs

- Your first call is grep, find or Read, and you have not checked for an index.
- You are about to grep or Read code yourself, no index exists, and no exception applies.
- You are writing a plan and about to run a lookup yourself.
- You are about to run `codegraph init` or any other indexing command.
- A subagent prompt asks it to grep for a function name.
- A Scout prompt holds two questions, or asks for file contents.
