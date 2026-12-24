---
name: review-requested-prs
description: Use when the operator asks to approve, review or work through open pull requests that list them as a requested reviewer, directly or through a team, including ones re-requested after an earlier approval, or to keep watching for new such requests. Not for the agent's own branch or diff before merge.
---

# Review requested pull requests

The main session lists, approves, dispatches and posts. Subagents read the code.

To watch for new requests, follow [watch.md](watch.md).

## 1. Queue

Run `gh search prs --review-requested=@me --state=open --json repository,number,title,author,url`. That qualifier includes team requests. `--user-review-requested=@me` returns direct requests only.

Fill the size and reason columns with `gh pr view <n> -R <owner>/<repo> --json additions,deletions,changedFiles,headRefOid,reviews,reviewRequests`. Print one numbered table:

| # | PR | Author | Size | In queue because | Proposed |
|---|---|---|---|---|---|
| 1 | owner/repo#n | login | +a −d, f files | direct, team `<slug>`, or re-request after your approval at `<sha>` | approve or review |

Propose approve for a small mechanical change, such as a dependency bump or a typo. Propose review otherwise.

Print every row in your own chat message, even when a subagent built the table. Then stop. The table is the only output until the operator picks by number. A request such as "do what makes sense" is no pick. Read no diff before the pick.

Act only on a pick made against that message in this conversation. Otherwise print the table and ask for confirmation.

## 2. Approve

For each row picked for approve, run `gh pr review <n> -R <owner>/<repo> --approve` at once. Read no diff, check no CI and wait for no check first. An approve never merges.

## 3. Review

Dispatch one background subagent per pull request, every pull request, whatever its size. The main session reads no diff.

- The operator approved it before: the subagent reviews only `gh api repos/<owner>/<repo>/compare/<approved_sha>...<head>`.
- That range holds a merge from the base branch: the subagent reviews only the pull request's own commits since the approval, and any conflict resolved by hand. `gh api repos/<owner>/<repo>/pulls/<n>/commits` lists the pull request's own commits.
- Otherwise: the subagent reviews the full diff at the head.

The subagent posts nothing. It returns the head SHA it reviewed, a verdict (`APPROVE`, `COMMENT` or `REQUEST_CHANGES`), a summary, and comments as `{path, line, body}` with `line` on the new side.

## 4. Post

Show each draft unless the operator already said to post the findings. Before each post, read the head again with `gh pr view <n> -R <owner>/<repo> --json headRefOid -q .headRefOid`.

- The head differs from the SHA the draft names: post nothing. Tell the operator and offer a new review.
- The head matches: post the review in one call.

```sh
gh api -X POST repos/<owner>/<repo>/pulls/<n>/reviews --input - <<'EOF'
{"commit_id": "<draft sha, 40 chars>", "event": "REQUEST_CHANGES", "body": "<summary>",
 "comments": [{"path": "src/invoice.ts", "line": 212, "side": "RIGHT", "body": "<comment>"}]}
EOF
```

Report each pull request: its review link, its approve, or why nothing was posted.

## Exceptions

Each case below overrides the sections above.

- **The operator names a pull request by URL or `owner/repo#n`, and says approve or review.** That is a pick. Act on it without a table.
- **The operator describes rows of the printed table, such as "the two dependabot ones", and the words match exact rows.** That is a pick. When the words leave a row in doubt, ask for the numbers.
- **The operator ties an approve to a condition, such as green CI.** Check that condition only, for each pull request on its own. Approve the ones where it holds. Leave the others unapproved and report what you saw.
- **The operator asks about a row before the pick.** Answer from `gh pr view <n> -R <owner>/<repo> --json title,body`. Read no diff. The question is no pick.
- **You reported the moved head, and then the operator orders the post on the reviewed commit.** Post the draft with its own SHA as `commit_id`, and report that the head has moved. An order from before your report does not count.
- **You have no tool that dispatches subagents.** Review the diff yourself, by the rules of section 3, and tell the operator so.
