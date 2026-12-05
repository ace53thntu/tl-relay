# Watch for new review requests

Use this when the operator asks to be told about pull requests that newly request their review.

## Start

1. Resolve `state_dir` per the `using-tl-relay` config rules. The state file is `<state_dir>/review-requested-prs/seen.json`.
2. Call the Monitor tool with `timeout_ms` 1800000 and this command, prefixed with the operator's `gh` identity rule, such as an inline `GH_TOKEN`:

   ```sh
   python3 <skill dir>/scripts/watch.py --state <state_dir>/review-requested-prs/seen.json
   ```

   The script polls every 300 s and owns the state file. Write no polling loop and no state file of your own.
3. Tell the operator in one line that the watch is running.

The first poll reports the whole current queue. Print its table too, even when the operator says they know the waiting pull requests: picks point at a printed table. A pull request that leaves the queue and comes back, such as a re-request after an approve, is reported again.

## Events

| Line or notice | Action |
|---|---|
| `{"event": "new", "prs": [...]}` | Build the §1 table from these `prs` only. Run no new search. Fill Size and reason with `gh pr view`, print every row in your own message, then stop for a pick. |
| `{"event": "error", "message": ...}` | Show the message. The script keeps polling. |
| Monitor timed out or the command exited | Start the same Monitor call again. Say nothing about the restart. |

A pick made on a table runs §2 to §4 for those rows. An instruction given before the table, such as "approve the small ones", is no pick.
