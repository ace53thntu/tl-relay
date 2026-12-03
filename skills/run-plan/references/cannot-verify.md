Read this when `review-change` returns "Cannot verify from diff" items, in a run-plan task review or in the final review.

An item that reports findings may be capped, such as `findings may be capped — rerun failed`, is no requirement. Write `Ruling: rerun <round> — findings may be capped — <cost>`. `<round>` names the task, any OpenCode attempt and the round. Examples: `Task 3 review round 2`, `Task 3 opencode attempt 2 closing review`, `Final review round 1`, `Final review round 2 (the re-review)`. A batch names its first task. Then run the same review round again with a fresh reviewer and the same inputs. That rerun counts toward no review cap or per-attempt review count. It adds no fix round or fix wave. Its return replaces this round's: act on it alone, then return to the step that sent you here. If the item comes back after the ruling for that same round, stop and ask the operator, under run-plan's stop condition 5. Every other item follows the steps and bullets below.

1. Read each item as a requirement the diff cannot show. It sits in unchanged code or, in a task review, spans tasks.
2. Check it yourself against the plan and the other tasks.
3. Confirmed gap: record it as a `scope` finding. In a task review, the fix loop takes it. In the final review's first round, the fix wave takes it. After the final re-review, it stays open under final-review.md's cap row.
4. Write one `Ruling:` line per item, then return to the step that sent you here.

- The rest of the review proceeds; these items hold nothing else up.
- The reviewer saw one task's inputs. You hold every task and the run's ledger, so the call is yours.
- The final reviewer saw the whole branch, but not the ledger. The call stays yours.
