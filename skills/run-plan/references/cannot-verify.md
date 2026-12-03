Read this when `review-change` returns "Cannot verify from diff" items, in a run-plan task review or in the final review.

1. Read each item as a requirement the diff cannot show. It sits in unchanged code or, in a task review, spans tasks.
2. Check it yourself against the plan and the other tasks.
3. Confirmed gap: record it as a `scope` finding. In a task review, the fix loop takes it. In the final review's first round, the fix wave takes it. After the final re-review, it stays open under final-review.md's cap row.
4. Write one `Ruling:` line per item, then return to the step that sent you here.

- The rest of the review proceeds; these items hold nothing else up.
- The reviewer saw one task's inputs. You hold every task and the run's ledger, so the call is yours.
- The final reviewer saw the whole branch, but not the ledger. The call stays yours.
