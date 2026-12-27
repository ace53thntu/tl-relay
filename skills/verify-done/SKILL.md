---
name: verify-done
description: Use when you are about to claim work is complete, fixed or passing, and before a commit or pull request. Run the verification commands and confirm the output supports the claim first; evidence comes before the claim.
---

# Verify before you call it done

Read the result of a check before you say anything positive about the work. Bending the wording of this rule bends its intent too.

## The rule

```
NO CLAIM OF DONE WITHOUT CURRENT EVIDENCE
```

Evidence is the output of a check you ran and read. It stays current until something it covers changes: the code, a dependency, the config, the environment or the base branch.

| Since the run | Do |
|---|---|
| Nothing it covers changed | Answer from that run. Name the command, the counts and the commit. Do not run it again. |
| Something it covers changed, whoever changed it | That result is void. Run the check again. |
| You cannot tell | Compare `git status` and HEAD with the state you tested. Still unclear? Run the check again. |

The rule covers every wording of a claim: a paraphrase, a hint of success, a "should pass", praise for the work.

## Gate

Go through these steps before a claim, a commit, a pull request, a task marked complete, the next task or a hand-off to an agent:

1. Name the command that proves the claim. Where the project `CLAUDE.md` has a "Verifiable success criteria" section, name the criteria before the work starts. Then check each one.
2. Run that command in full, unless you hold current evidence.
3. Read the whole output, the exit code and the failure count.
4. State the claim together with its evidence. When the output does not support it, report the actual status.
5. When the check cannot run now, say which check has not run. Make no claim about it.

## What each claim needs

| Claim | Evidence required | Not enough |
|---|---|---|
| Tests pass | Test command output showing 0 failures | A run from before the last change, or "should pass" |
| Linter clean | Linter output showing 0 errors | A partial check, or extrapolation |
| Build succeeds | Build command exits 0 | A passing linter, or logs that look fine |
| Bug fixed | The original symptom tested and passing | Changed code and an assumed fix |
| Regression test works | A verified red-green cycle: it fails without the fix and passes with it | One passing run |
| Agent completed | A VCS diff showing the changes | The agent's own "success" report |
| Requirements met | A line-by-line checklist | Passing tests |

An agent's report is never evidence. Read the diff and check its claims yourself before you repeat them.

## Definition of Done for a task

[core.md](core.md) is the Definition of Done for every task. The session runs each check itself.
