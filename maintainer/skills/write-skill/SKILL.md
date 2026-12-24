---
name: write-skill
description: Use when an agent receives skill-writing work for `tl-relay/skills`, whether authoring a fresh SKILL.md from a request that only describes its job or revising one that exists. Applies in place of brainstorm for this work. Also use when the result must clear the overlap test and the trigger suite.
---

# Write skill

First message to the user: "write-skill: working on the <name> skill."

This procedure covers `tl-relay/skills/` and `tl-relay/maintainer/skills/`. For a skill directory elsewhere, stop and tell the user.

Follow the wording of each step. Bending a step's wording breaks its intent too.

## Workflow

1. Check the need: reusable, not obvious, not enforceable by a script or validator. If the request looks unfit, never decline alone. Tell the operator why and wait: continue to step 2, sharpen the request, or drop. On drop, stop. With no operator, report the request, why it looks unfit and the choices to the caller, then stop.
2. Classify the skill: discipline, technique, mental model or reference. Only a discipline skill takes the steps marked for discipline.
3. Run the baseline: [baseline.md](baseline.md). Write no skill text before it shows the failure. An edit counts.
4. Name the failure class, pick the guidance form, and sample the wording: [baseline.md](baseline.md).
5. Have the blind author write the trigger and held-out prompts: [trigger-prompts.md](trigger-prompts.md).
6. Draft SKILL.md and its companion files: [body-rules.md](body-rules.md).
7. Run the with-skill pass by path: [baseline.md](baseline.md).
8. Tune the description with the `tune` command: [trigger-prompts.md](trigger-prompts.md). A tuning FAIL stops nothing.
9. Commit the work, then run the `score` command and gates 1, 3 and 4. Push only after `score` exits 0 and those gates pass: [gates.md](gates.md).
10. Record each before/after pair (see "Evidence").
11. After merge, update the main checkout with `git -C <main> pull --ff-only`. Then install with `ln -sfn <main>/skills/<name> ~/.claude/skills/<name>`, or `<main>/maintainer/skills/<name>` when the skill lives under `maintainer/`. `readlink` on the link must print that source path, and `test -e ~/.claude/skills/<name>` must exit zero. Then follow "Push gate install" in [gates.md](gates.md). Then run `bash <main>/skills/tests/run-triggers.sh`. Every prompt must pick its expected skill. Rerun a FAIL once, because one result is noisy. If it fails again, report it to the operator or caller. On `ERROR` or exit 3, rerun once, then report the output and exit code to the operator.

Finish and verify one skill before starting another.

## Evidence

- The run ledger holds each baseline choice, its verbatim excuses, the failure class, the guidance form and each with-skill result.
- The PR description carries every before/after pair. The ledger goes after merge, so the PR keeps the record.
- The PR description names no ledger path, local path or private source.

## Exceptions

Each case below overrides the steps above and the companion files. The gates still run on every commit.

- **The edit changes no rule: a typo, a dead link, a renamed path.** Fix it at once, with no baseline and no pair. An edit that changes what an agent must do is no typo, whatever the request calls it.
- **The operator orders a return to text that was merged before.** Restore that text exactly, with no new baseline. Any wording on top of it needs its baseline.
- **The operator says to skip the baseline.** Write the text. The wording sample and the with-skill pass go too, because both compare with a baseline. State in the report and the PR that nothing was measured. "It is obvious" or "be quick" does not mention the baseline, so it is no skip.
- **The `name` and the `description` stay as they are, and the skill has prompt files.** Skip step 5, and run `score` without `--heldout`.
- **Gate 1 fails only on time, and it ran beside other heavy commands.** A timeout is a failure on time, and so is an assertion on elapsed time. Run the whole of gate 1 once more, alone. A pass counts, and the PR names both runs. After a second failure, or with any other error among the failures, the gate failure rule applies.
- **The operator drops an excuse table after runs without it complied.** Remove it. Those runs are the evidence.

Restart the step if you wrote skill text before a subagent ran, or read held-out prompts while tuning.
