# Verify a web app

## Start

- Take the build and start commands from the scripts, the Dockerfile and the runbook of the repository.
- Serve a local stub for each back end. Copy the response shapes from the API client and its types.
- A hard-coded host ignores env settings, and a patch of `fetch` misses other runtimes, such as middleware. Replace that host with the stub in a scratch copy of the checkout, and start the copy. Before the first request, search the copy for the old host. After it, find the call in the stub's log.
- A page calls hosts of its own, such as analytics, fonts and SDKs. Before the first page opens, make the browser block every request that is not local. Block service workers too, because they get past a request filter.
- Drive a real browser. Use the browser tool the agent has, else a Playwright script kept outside the repository.
- For a bug fix, build the parent commit as well. The bug must show there, or the check proves nothing.

## Use it

1. Find how a user reaches the page: a link, a redirect, or a host app that opens a web view.
2. Arrive the same way, with the same URL, cookies, storage and user agent.
3. Walk through the changed flow. Take a screenshot at each step, and look at it.
4. Read the console errors and the failed requests of each page.
5. Check what the page sent to the back end, such as locale, country, token and ids.

## Try to break it

| Try | Look at |
|---|---|
| Cookies or storage left by an earlier session, user or language | Wrong user, country or text |
| Reload, back, and the same link opened twice | Lost or doubled state |
| Empty, very long and invalid input, and a double click | Messages, duplicate requests |
| A phone width near 400 px | Overlap, hidden controls |
| A failed or slow back-end call | Error state, endless spinner |
| A page the change must not touch | Same result as on the parent commit |

Skip a row only when the change cannot reach it.
