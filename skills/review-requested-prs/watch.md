# Watch for new review requests

Use this when the operator asks to be told about pull requests that newly request their review.

## Start

1. Resolve `state_dir` per the `using-tl-relay` config rules. The state file is `<state_dir>/review-requested-prs/seen.json`.
2. Call the Monitor tool with `timeout_ms` 1800000 and this command, prefixed with the operator's `gh` identity rule, such as an inline `GH_TOKEN`:

   ```sh
   python3 <skill dir>/scripts/watch.py --state <state_dir>/review-requested-prs/seen.json --fresh
   ```

   Add `--fresh` on the first call of a watch only. It deletes the state file, so the first table shows the waiting queue, within the age window below. A re-arm after a timeout or exit omits it.

   The script polls every 300 s and owns the state file. It reports only pull requests opened within the last 3 days (`--max-age-days`, default 3). An older pull request never appears, even when its review is requested again. Write no polling loop and no state file of your own.
3. Tell the operator in one line that the watch is running.

The first successful poll after a `--fresh` start reports the queue opened within the window, even when it comes after a re-arm. Print its table too, even when the operator says they know the waiting pull requests: picks point at a printed table.

## Events

| Line or notice | Action |
|---|---|
| `{"event": "new", "prs": [...]}` | Build the §1 table from these `prs` only. Run no new search. Fill Size and reason with `gh pr view`, print every row in your own message, then stop for a pick. |
| `{"event": "error", "message": ...}` | Show the message. The script keeps polling. |
| Monitor timed out | Start the same call again, without `--fresh`. Say nothing about the restart. |
| Command exited | Show the exit status. If an earlier exit was restarted and no Monitor timeout came since that restart, tell the operator the watch stopped and do not restart. Otherwise start the same call again, without `--fresh`. |

This overrides §1's numbering from 1. Row numbers continue across the tables of one watch: the second table starts after the last number of the first. A pick may name a row of any table printed in this watch.

When the operator asks to stop the watch, stop the Monitor task and say so in one line. Do not restart it.

A pick made on a table runs §2 to §4 for those rows. An instruction given before the table, such as "approve the small ones", is no pick.
