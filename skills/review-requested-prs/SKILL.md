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

## Excuses

| Excuse | Answer |
|---|---|
| "A quick CI look before approving is harmless." | Approve means approve now. The operator did not ask for checks. |
| "This diff is tiny, so I can read it myself." | Every review goes to its own subagent. |
| "The new commits do not touch the commented lines." | A moved head means no post. Offer a new review. |
| "Read-only calls need no pick." | Before the pick, the table is the only output. |
