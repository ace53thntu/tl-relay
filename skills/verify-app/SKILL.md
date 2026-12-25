---
name: verify-app
description: Use when a change to a back-end service or web app has only automated checks behind it and nobody has exercised it live, or when someone asks if a commit, endpoint or page behaves as intended ahead of a release or merge. Also use when "good to go" would rest on tests, types and lint alone, or when an app must be launched locally to prove a fix.
---

# Verify a change in the running app

Start the app and use the change as its caller does.

## Steps

1. **Recipe.** Start from `<runtime>/verify-app/<repo>.md` when it exists. Resolve `<runtime>` per [config.md](../using-tl-relay/config.md). `<repo>` is the last segment of the `origin` URL, without `.git`.
2. **App type.** Find the package that holds the changed files, subdirectories included. Read its page whole:

   | The package | Page |
   |---|---|
   | Answers HTTP requests | [service.md](service.md) |
   | Renders pages in a browser | [web.md](web.md) |
   | Does both, and both changed | Both, `service.md` first |
   | Is a mobile app, a library or a command-line tool | None. Report `App run: none` with this reason |

3. **Hosts.** Before the start, list every host in the final config: env files, overrides and defaults in the code. Committed `sample`, `example` and `integration` files often name shared systems. Point every non-local host at a stub or a closed local port. Never use production. When no local start works, ask before you read from a shared test system.
4. **Before list.** Save the ports, containers and volumes. Each time you remove a container, even to replace it, use `docker rm -f -v`.
5. **Use it, then try to break it,** as the page says. Save responses, logs and screenshots to files.
6. **Stop** only what this run recorded when it started it: process ids and named containers. Take the list again and report each difference. Never kill or delete from a name pattern, a `prune` or a list comparison.
7. **Save the recipe:** start commands in order, env keys with local values, stubs and the readiness check. Add each failure with its fix. Write no secret.
8. **Answer** as below.

## Answer

```text
App run: `npm run dev` on 8080 with Postgres and Redis in Docker; POST /invoices, 6 requests
Inputs: 14 keys from src/forms/invoice.ts and src/forms/credit-note.ts; 2 of 2 variants sent
Verdict: Defect found
Seen: 201 and one row. The same request sent twice at once writes two invoices.
Evidence: /tmp/verify/responses.log, /tmp/verify/rows.txt
Hosts: all local; payment host set to 127.0.0.1:9
Not covered: the real payment provider
Left running: nothing (ports, containers and volumes match the before list)
Recipe: saved
```

- The verdict is `Verified`, `Defect found` or `Not verified`.
- `Verified` needs a request or a screen in the started app, and its result read by you.
- Every oddity goes into `Seen`, even when the code intends it.
- `Inputs` names the forms or screens that set the values. Without them, write `invented data`.
- `App run: none` needs a reason and gives `Not verified`.
- Tests, an in-process test client, a type check, a linter and a code read are not an app run.
- A limit on the test suite is no limit on the app run.
- `Hosts` covers every start, failed ones too. Name each outside host that something tried to reach.
- `Left running` comes from the comparison in step 6, never from memory.
