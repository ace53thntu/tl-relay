# Workspace config

Every skill resolves its paths from this page. Each skill runs with no config file.

## Lookup

- The start directory is the session's working directory. Inside a linked git worktree, it is the main worktree: the parent of `git rev-parse --path-format=absolute --git-common-dir`.
- Walk up from the start directory to the nearest `.tl-relay/config.yaml`. The walk stops before `~`. A bare `.tl-relay/` directory is no marker.
- `~/.tl-relay/config.yaml` is the fallback. The workspace file wins key by key over it, and a key in neither file takes its default.

## Workspace

- The workspace root is the directory that holds the `.tl-relay/` of the found workspace config. Without one, it is the git top level of the start directory, else the start directory.
- `<workspace>` is the root's basename. Two workspace roots with the same basename share one `<runtime>`; set `state_dir` in one of them.

## Paths

- `<runtime>` is `<state_dir>/<workspace>`. `state_dir` defaults to `~/.tl-relay`.
- A relative value resolves against the workspace root, and a leading `~/` means the home directory. Skills pass absolute paths to scripts and subagents.

| Output under `<runtime>` | Written by |
|---|---|
| `specs/YYYY-MM-DD-<slug>.md` | `brainstorm` |
| `plans/YYYY-MM-DD-<slug>.md` | `write-plan` |
| `plans/lld/` | `write-lld` |
| `designs/<handle>/` | `tl-design`, `write-*`, `ingest-sources` |
| `hlds/<slug>.md` | `write-hla` |
| `plans/spikes/YYYY-MM-DD-<slug>.md` | `write-spike` |
| `plans/postmortems/YYYY-MM-DD-<slug>.md` | `write-postmortem` |
| `plans/tech-debt/YYYY-MM-DD-<slug>.md` | `write-tech-debt` |
| `plans/load-tests/YYYY-MM-DD-<slug>.md` | `write-load-test` |
| `audits/` | `technical-writing` |
| `plan-runs/<plan>/` | `run-plan` |
| `metrics/run-plan-tasks.jsonl` | `run-plan` |
| `verify-app/<repo>.md` | `verify-app` |
| `handoffs/YYYY-MM-DD-HHmmss-<slug>-handoff.md` | `handoff` |
| `wiki-check/held.txt` | `check-wiki` |

- `<design root>` is the directory that holds `designs/`: `<runtime>`, or the parent of `designs/` in a `CLAUDE.md` override.
- The `CLAUDE.md` section "Skill output targets" outranks each default, design sets included.
- `designs/<handle>/runs/` and `designs/<handle>/publish/` never follow the override and stay under `<runtime>`.

## Worktrees

- The root is the `CLAUDE.md` section "Worktree location", else `$WORKTREE_ROOT`, else `worktree_dir`, else `<state_dir>/worktrees`.
- Layout: `<root>/<repo>/<branch>`.

## Unset knowledge_dir

- `knowledge_dir` has no default. When set, it resolves against the workspace root, and it never resolves against a worktree.
- When it is unset, skip each of these steps and say so in one line:
  - reading hub pages (wiki, glossary, ADRs);
  - writing ADRs and glossary terms;
  - adding hub `index.md` entries;
  - reading `_templates/`;
  - running the hub `lint.sh`.
- `check-wiki` works only on the hub, so it stops.

## OpenCode implementer

- `implementers.opencode.model` names the model as `provider/model#variant`, for example `opencode-go/deepseek-v4.1-flash#high`.
- `implementers.opencode.repos` lists repo names. A repo matches exactly on the last segment of its `origin` URL, with `.git` stripped.
- A task runs on OpenCode only when its repo is in `repos` and in the plan's `affects:`.
- Once the `implementers.opencode` block exists, `model` is required. An empty `repos` sends every task to Sonnet.
- When the keys are unset, every task runs on Sonnet.
- tl-relay needs OpenCode v2. A live run passed on 2.4.2.
- The script passes only PATH, HOME and TMPDIR to OpenCode. OpenCode auth must live under the default data dir. Commits must not need the SSH agent or GPG signing. On macOS the secret guard closes SSH key files, so commit signing with one fails.
- Turn off both OpenCode console privacy settings. tl-relay cannot check them:
  - "Allow free endpoints that train on request data"
  - "Allow paid endpoints that train on request data"

## Red check

`run-plan` proves from the commits of a task that a new test failed on an assertion before its code. The optional key `red_check` turns this on, with one entry per repository. A repository matches by the last segment of its `origin` URL, with `.git` stripped. Without an entry, `run-plan` skips the check for that repository and says so in its ledger.

```yaml
red_check:
  example-service:
    runner: vitest
    command: [nice, -n, "19", env, CI=1, node, node_modules/vitest/vitest.mjs, run, --config, vitest.unit.config.ts,
              --maxWorkers=1, --cache=false, --reporter=json, "--outputFile={report}", "{files}"]
    source: ["src/**/*.ts", "!**/*.d.ts"]
    tests: ["**/*.test.ts", "**/__mocks__/**", "test/**"]
    run: ["src/**/*.test.ts"]
    skip: ["**/*.integration.*"]
```

| Key | Meaning |
|---|---|
| `runner` | `vitest`, the only runner the script reads |
| `command` | The test command as a list. `{report}` is the path of the JSON report, and `{files}` is the test files |
| `source` | Files whose change needs a failing test first, minus the `tests` files. A `!` pattern excludes files without runtime behaviour |
| `tests` | Every file that a commit of failing tests may add or change, helpers and fixtures included |
| `run` | The test files the command can run |
| `skip` | Optional. Files matched by `run` that it cannot run, such as tests that need Docker |

- Keep `env, CI=1`. It makes Vitest refuse `it.only` and a missing snapshot, which would else hide a broken test.
- Start the runner from `node_modules` by its file. `npx` can fetch another version from the network.
- A Testing Library query that finds no element, such as `getByText`, counts as a failed assertion. A query that finds several elements does not.
- Keep `--cache=false`. The copy links the folders of the real `node_modules`, so a cache in a folder there would write into it.
- The folders `.cache`, `.vite` and `.vite-temp` of `node_modules` start empty in the copy. A tool that keeps a download there fetches it again on each run.
- Patterns are relative to the repository root and take `*`, `**`, `?` and a leading `!`. The script refuses braces.
- The copy of a commit gets each `node_modules` that lies at the root or beside a `package.json`. A link to a package folder of the repository leads to the code of that commit.
- A repository cannot join when an installed package imports one of the repository's own packages. That import reads the worktree and not the commit.
- The copy holds no ignored file, such as `dist` or a generated client. When the tests need one, build it in `command`: start with `bash -c`, build, and end with the test runner. The build must write outside `node_modules`, because an installed package there is a link to the real folder.
