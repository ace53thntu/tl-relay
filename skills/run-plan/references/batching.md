Read this when run-plan tasks repeat one small edit across files. Examples: a one-line fix, a constant change, an added field.

1. Check that each such task stands alone and is the same kind of edit.
2. Run `task-brief` once for each task. Never merge or edit a brief.
3. Send every brief, in task order, to a single implementer subagent. Its report path comes from the first task's brief. The template's task line names every task, and its brief cell lists every brief path.
4. Review the combined diff as one unit. Its Task input is every brief plus the one report file. The design-doc lane skips this review.

- Do not split such a batch into one subagent per task.
- A task that calls for its own judgment still gets its own dispatch.
- So does a task with its own tests or its own review surface.
- A batch holds only tasks marked plain `sonnet` or carrying no mark. A `sonnet — <reason>` task runs alone, because its reason asks for its own review.
- With a red check, a batch holds only tasks marked `**Test-first:** exempt` and tasks without a source change. A task that needs a red mark runs alone, because one red test would clear the whole batch. Run `task` once for the batch, with `--exempt` when its tasks change source files.
- A task whose mark is `**Implementer:** opencode` never joins a batch. Attempts, ledger lines and fallback count per task, so it runs alone.
- Before dispatch, write `Task <N>: in batch <list> (BASE <sha>)` for each task, with `<list>` naming every task in the batch. You write each later status line once per task, with the same text. Write each `Task <N>: pre-existing:` or `minor (deferred)` line once, with the batch's first task as `<N>`. Write each `Ruling:` line once.
