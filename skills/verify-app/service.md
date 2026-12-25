# Verify a service

## Inputs

Finish this section before you start anything. When you can dispatch a subagent, give it this section as its whole task.

1. Find who calls the route: a web client, a mobile app or another service. Search the sibling repositories too.
2. Read the variants from the caller's own constants or types, such as the values of a category.
3. Write `inputs.md`, a table with one row per key of the request body: `Key | Code that sets its value | Variant`.
   - A form, a screen or a constant sets a value. The function that sends the request only passes it on, so it never fills this column.
   - A spread or a free-form map such as `...draft.extra` is not one key. Open every place that writes that object, and add a row per key it writes.

## Start

- Take the start command, port and versions from the scripts, compose files, test setup and runbook of the repository.
- Run each dependency in a named container, bound to `127.0.0.1`. Run every migration on the empty database.
- Turn on the flags that the changed path needs. Compare them with the config of the deployed environments.
- Turn off the consumers and scheduled jobs that the change does not touch.
- Stub each neighbour service, and sign a test token with a local key. Change no application code for this.
- Wait for the readiness route, not for a fixed time.

## Requests

1. Build one request per variant from `inputs.md`, with every key of that variant. Test fixtures repeat what the author already knew.
2. Read the response. Then read everything the change wrote: the whole row, message or file, and the log lines.
3. Go through `inputs.md` row by row, and note what the change did with each key.
4. Judge each key by the purpose of the change, as its title, ticket or design states it. A list or a rule in the code is the implementation, not the purpose. A gap between the two is a defect.
5. Send the same requests to the app without the change: its flag off, or the parent commit. The results must differ, or the check proves nothing. Without this run, the verdict is never `Verified`.

When you find no caller, say so under `Not covered`.

## Try to break it

| Try | Look at |
|---|---|
| The same request twice, then twice at once | Duplicates, counters |
| A missing field, a wrong type, an unknown field | Status code, and whether anything was written |
| No token, and a token of another user | Status code, and whether anything was written |
| The new table, topic or dependency unavailable | The response, and whether the log line names the cause |
| A request the change must not touch | Same result as on the parent commit |

Skip a row only when the change cannot reach it.
