# tl-relay maintainer notes

This folder holds the operator's tooling. Claude Code never loads it, though the plugin cache copies the folder. The plugin and `npx skills` expose the root `skills/`, `agents/` and `hooks/` only.

`maintainer/sdlc.py` has two commands. `install` registers the guardrail hooks and writes `env.sh`. `check-neutral` scans committed files for the home's neutrality patterns.

## Repository layout

| Path | Holds |
|---|---|
| `maintainer/sdlc.py` | The command line: `install` and `check-neutral` |
| `maintainer/runtime/` | The modules behind those two commands, and their tests |
| `maintainer/hooks/` | Guardrail hooks, `git-pre-push`, the settings fragments that register them, and their tests |
| `maintainer/skills/` | The operator-only skills `write-skill` and `retro` |
| `maintainer/tl-relay.yaml` | Repository config. It holds only `apiVersion` and `kind` |
| `maintainer/tl-relay.example.yaml` | The template for the local config |
| `maintainer/ci/stub-claude` | The stub `claude` for a local test run, put first on `PATH` |
| `skills/`, `agents/`, `hooks/` | The public plugin content. Root `hooks/` holds the bootstrap hook and the lesson hook |
| `.claude-plugin/` | `plugin.json` and `marketplace.json` |
| `config.example.yaml` | The template for a workspace's `.tl-relay/config.yaml` |

## Requirements

- macOS or Linux, with `/usr/bin/python3` 3.9 or later. The runtime uses only the standard library.
- Claude Code (`claude`).
- `git` and `gh`. `tl-implement` pushes branches and opens pull requests.
- `jq` for the hooks.
- `vale` for the writing gate of `tl-design`.

## Install

1. Clone the repository outside the workspace it works on.
2. Create the home, which holds the local config. `install` does not create it. Any absolute path works. Without `--home`, the tooling falls back to `~/.tl-relay`.

   ```sh
   mkdir -p <home>
   ```

3. Copy `maintainer/tl-relay.example.yaml` to `<home>/tl-relay.yaml` and set `project.root` to the workspace root.
4. Preview the hook changes:

   ```sh
   /usr/bin/python3 maintainer/sdlc.py install --dry-run --git-hook --home <home>
   ```

5. Install the hooks:

   ```sh
   /usr/bin/python3 maintainer/sdlc.py install --git-hook --home <home>
   ```

6. Link every skill and agent into `~/.claude`. Run it from the checkout root. The loop skips a name that already exists there and prints it:

   ```sh
   mkdir -p ~/.claude/skills ~/.claude/agents
   for skill in "$PWD"/skills/*/SKILL.md "$PWD"/maintainer/skills/*/SKILL.md; do
     dir=$(dirname "$skill")
     link=~/.claude/skills/$(basename "$dir")
     if [ -e "$link" ] || [ -L "$link" ]; then echo "skip $link"; else ln -s "$dir" "$link"; fi
   done
   for agent in "$PWD"/agents/*.md; do
     link=~/.claude/agents/$(basename "$agent")
     if [ -e "$link" ] || [ -L "$link" ]; then echo "skip $link"; else ln -s "$agent" "$link"; fi
   done
   ```

   Link into `~/.claude` even when you use another Claude config directory. The `technical-writing` skill runs its Vale wrapper from `<skill dir>/vale/run.sh`.

`--git-hook` also writes `<git-common-dir>/hooks/pre-push`, which runs `maintainer/skills/write-skill/scripts/final_run.py check` from the main checkout before every push. A plain `install` never writes it and prints one line when it is missing or names another home. `install --git-hook` exits 1 and changes nothing on a `pre-push` it did not write, when `core.hooksPath` is set, and when the main checkout lacks `final_run.py` or `maintainer/sdlc.py`. A plain `install` also prints one line for those cases and for a hook that is not executable.

`install` writes `<home>/env.sh` and the rendered hook fragments under `<home>/hooks/`. It merges the hooks into the `settings.json` of each directory in `install.claude_config_dirs`, and into `<project.root>/.claude/settings.json`. A second run with the same `--home` changes nothing. A bare rerun in a shell without `TL_RELAY_HOME` looks in the default home `~/.tl-relay`. It exits 1 when a user `settings.json` names a different home. Without a local config, `install` exits 1.

`install` also writes `TL_RELAY_HOME` into the `env` block of each user `settings.json`, and keeps the other `env` keys. `install` adds `TL_RELAY_HOME` to `<project.root>/.claude/settings.json` only when `install.secret_guard` sets `log` or `deny` on that directory. Do not commit that file after such an install. When that file names a different home, `install` exits 1. `install --home` replaces the key in a guarded project directory and removes it in any other. When `settings.local.json` names a different home, `install` exits 1 and asks you to delete the key.

- Open Claude Code sessions pick up the new home after a restart.
- Without `--home`, `install` uses `TL_RELAY_HOME` from the shell, else the default home `~/.tl-relay`. It exits 1 when a user `settings.json` already names a different home. Pass `--home` to replace it.
- `maintainer/sdlc.py` run outside Claude Code needs `TL_RELAY_HOME` in your shell profile, or it uses the default home.
- When the home sits on a volume that is not mounted, `require-guardrails.sh` denies every other tool in every Claude Code session. Read, Edit, Write, Glob and Grep stay allowed. Mount the volume to fix it.
- When the tl-relay checkout sits on the unmounted volume, the hook script is missing and `/bin/sh` exits 127. Claude Code treats that exit code as non-blocking, so the guardrails are off.
- Inside Claude Code, the `settings.json` value beats a shell `export`. One Claude config directory therefore holds one home, and the last `install --home` wins in user settings. Each `<project.root>/.claude/settings.json` keeps the old home in its hook commands until `install` runs again for that `project.root`.

## Secret guard

### What it protects

| Kind | Names or paths |
|---|---|
| Protected names, any directory | `.env`, `.env.*`, `.env.keys`, `*.key`, `*.pem`, `*.p8`, `*.p12`, `*.jks`, `*.keystore`, `.npmrc` |
| Protected paths under the home directory | `.ssh`, `.aws`, `.netrc`, `.docker/config.json`, `.config/gh/hosts.yml` |
| Readable names | `.env.example`, `.env.sample`, `.env.template`, `.env.*.example`, `.env.*.sample`, `.env.*.template`, `cert.pem`, `cacert.pem`, `*bundle.pem`, `debug*.keystore` |
| Readable paths under the home directory | `.ssh/config`, `.ssh/known_hosts`, `.ssh/*.pub`, `.codegraph/daemon.key` |
| Readable repository `.npmrc` | One with no literal credential, such as one naming an environment variable. The guard finds the repository from the working directory, a leading `cd`, a directory flag such as `git -C`, an absolute path, or an absolute path assigned to a variable, as in `W=/work/app; cd $W` |
| Readable home `.npmrc` | `~/.npmrc` with no literal credential, in Claude Code only. A link to a protected file stays closed, and the OpenCode runner keeps the file closed. |
| Readable home Docker config | `~/.docker/config.json` with no credential, for shell commands in Claude Code only. A file that is a link, sits below a link or is not valid JSON stays closed. The file tools and the OpenCode runner keep the file closed. While the file is open, a command can also delete, rename or hard-link it, as with a safe `.npmrc`. |
| Readable committed env files | `.env` and `.env.*` files that the current commit holds and no ignore rule matches. `.env.keys`, and a name that also matches a key pattern, such as `.env.pem`, stay protected. A model, an OpenCode task included, can read these files. |
| Readable package files | `*.pem` and `*.key` inside `node_modules` and the package manager stores |
| Readable session keys | `sessions/<digits>.<64 hex characters>.key` in any directory, the name Claude Code gives its own session keys. The guard does not protect these keys or the CodeGraph key: a model, an OpenCode task included, can read, change and commit them. |

### Turn it on

The guard needs macOS. Add `secret_guard` under the existing `install:` key in `<home>/tl-relay.yaml`, and keep one `install:` key in the file. The template already has an `install:` key, and a second `install:` key makes the loader drop one of them without an error. For example:

```yaml
install:
  claude_config_dirs: ["~/.claude"]
  secret_guard:
    "~/.claude": log
```

`install.secret_guard` maps a Claude config directory to `log`, `deny` or `remove`. The operator starts with `log` and changes it to `deny` after the log day. For `log` and `deny`, `install` sets `CLAUDE_CODE_SHELL_PREFIX` to `secret-guard-shell.py` and registers `secret-guard-files.py` and `require-secret-guard.sh`. In `deny` mode, before each Bash or Monitor command, `require-secret-guard.sh` checks the sandbox canary and denies the command without an active sandbox. Run `/usr/bin/python3 maintainer/sdlc.py install --home <home>`, then restart each Claude session. `log` records and allows; `deny` blocks; `remove` uninstalls. The OpenCode runner exits 8 when the worktree tracks a key file, an `.npmrc` with a literal credential, or an env file that an ignore rule matches or that no commit holds yet. It exits 9 when the guard fails. It exits 10 when the guard keeps a tracked `.npmrc` closed for the runner itself. Name the worktree in the Bash command, as in `W=<worktree> bash <script>`.

### Log first

Run one day in `log` mode, then run the report with `TL_RELAY_HOME` set. Save the report each day, because macOS can drop the older sandbox log entries within a day or two.

```sh
TL_RELAY_HOME=<home> /usr/bin/python3 maintainer/hooks/secret-guard-report.py
```

The report covers the last 24 hours without `--since`; pass `--since 'YYYY-MM-DD HH:MM:SS'` to change that. Each report line is `<count> <program> | <process> | <path>`, for example `3 pnpm | node | /work/app/.env.integration`. `<program>` is the start of the command and leads to the `command` words. `<process>` is the program that opened the file. `<path>` is the file; add it to `opens` as a path or a glob. Three special values can appear. `unparsed` means the guard could not name the program. `unknown` means no recorded command matches. `file tool` marks a Claude file tool, with the tool name in the second column. An `exceptions` row does not help a `file tool` line; `not_secret` does, for a tracked file. `not_secret` does not help a `file tool` line for Grep: `log` mode records every Grep call, and `deny` mode always blocks Grep. A variable assignment before the command, as in `CI=1 pnpm test:integration`, voids a built-in exception, and the report leaves the assignment out of `<program>`. An operator row matches only when its `command` includes the assignment, as in `CI=1 pnpm test:integration`. Write the assignment in the row without quotes. The prefix `GH_TOKEN=$(gh auth token -u <account>)` keeps a built-in exception. Leave that prefix out of an operator row.

Pass `--shapes` to see the shape of each command in place of `<program>`, for example `cd _ && git fetch _ | tail _`. Each `commands.jsonl` entry holds it as `shape`. A shape keeps a program name without its directory, plus subcommands, operators and shell keywords. A quoted or variable program name becomes `_`. The shape replaces every argument, option, assignment and path with `_`, and leaves out comments. One `_` can stand for several words in a row. `…` marks the point where the guard stopped, such as a heredoc, a command substitution or the 200-character limit. Use the shape to find the command, not as the `command` words of an `exceptions` row.

`log` mode records and allows the reads that `deny` mode blocks. Three cases still fail. An invalid `secret-guard.json` stops each command, `sudo` does not start, and the wrapper refuses every command on Linux. Add `exceptions` and `not_secret` entries to `<home>/secret-guard.json` in an editor outside Claude Code. For example:

```json
{
  "exceptions": [{"command": "pnpm test:integration", "opens": ["*/.env.integration"]}],
  "not_secret": {"app": ["certs/dev.p12"]}
}
```

Each `exceptions` row names command words and the files that command may open. Each `opens` entry is an absolute path or a glob; the guard does not expand `~`. Add a row such as `{"command": "npm i", "opens": ["*/.npmrc"]}` for `npm i`. The `not_secret` key is the repository name from the `origin` URL; each glob is relative to the repository root. `not_secret` covers files git tracks and the repository-root `.npmrc`. An untracked file, such as an ignored `.env.local`, stays denied; give it an `exceptions` row, which covers shell commands and not the file tools. A committed env file, `.env.keys` and names that match a key pattern aside, needs no `not_secret` entry unless an ignore rule matches it.

Next, set `deny`, run the install, and restart each session.

### Built-in exceptions

| Command | Opens |
|---|---|
| `pnpm install`, `pnpm add`, `yarn install`, `npm ci`, `npm install` | Every file named `.npmrc` on the machine. When an `.npmrc` is a link to a protected file with another name, that file stays closed. `npm` then runs without its settings and shows no error, most `pnpm` versions print a warning, and `yarn` 1 stops with `EPERM`. Move the file to an ordinary folder and keep the name `.npmrc`, because the guard does not protect a file named `npmrc`. An operator row that ends in `/.npmrc` follows the same rule. |
| `git fetch`, `git pull`, `git push`, `git clone`, `git ls-remote` | `~/.ssh` and `~/.config/gh/hosts.yml`, and files that links there point to, when no other rule protects them |
| `git add`, `git commit`, `git switch`, `git checkout`, `git stash`, `git merge`, `git rebase`, `git pull`, `git worktree add` | Protected files that the repository tracks, when the file holds the content that the index or the last commit holds for it. A tracked link, a path behind a linked directory and a path that holds `*` open nothing. |
| The `gh` subcommands that work with GitHub, such as `pr`, `issue`, `repo`, `run`, `api` and `release`, plus `gh auth status` | `~/.config/gh/hosts.yml`, or the file it links to, when no other rule protects that file |
| `rm`, `git clean` | Deletion of protected files, with no read access |
| `git worktree remove` | Deletion of protected files, and read access to the protected files that the removed worktree tracks, under the rules of the `git add` row |

- An exception applies to one simple command. A pipe, `;`, `&&`, a redirect, a command substitution or an unquoted newline voids it. A `$`, a backtick or a backslash anywhere in the command also voids it, even inside quotes. One case is permitted: a `$` or a backslash inside single quotes in a `gh` command, as in `gh pr list --json name --jq '.[]|"\(.name)"'`. In a `gh` command, an unquoted `*`, `?` or `[` voids the exception, because the shell can expand it to a link. Quote a URL that holds one, as in `gh api 'repos/<owner>/<repo>/pulls?state=open'`. `gh gist create`, `gh release create` and `gh release upload` expand patterns themselves, so in these three a wildcard or a backslash voids the exception inside quotes too. That covers the text of `--notes`, `--title` and `--desc`; put release notes in a file and pass `--notes-file`. A leading `cd <path> &&`, a trailing `2>&1` and the prefix `GH_TOKEN=$(gh auth token -u <account>)` are permitted. An argument that names a path below `/.vol/`, `/.nofollow/` or `/.resolve/` voids an exception for a file under the home directory, because macOS opens any file through these roots. Put text that quotes such a path in a file, as in `gh pr create --body-file`. A folder in `cd`, `git -C` or a similar flag voids a built-in exception when it is below one of these roots, or when a `..` in it follows a link to another place. A `cd` path that starts with `+` voids every exception, because zsh reads `+0` as an entry of its folder stack; write `cd ./+0` for a folder with that name. When Claude Code starts with `GIT_DIR`, `GIT_WORK_TREE` or `GIT_COMMON_DIR` in its environment, no built-in `git` exception applies, because these variables move the folder from which git reads a relative path. A variable that a session hook exports later is not seen.
- An exception for a protected home path does not lift the other rules. A link in `~/.ssh` to `~/.aws/credentials`, to a project's `.env` or to a key such as `~/keys/work.pem` stays closed, so `git` cannot use that key. The same holds for a key with a protected name when `~/.ssh` itself is a link. Move the key into a real `~/.ssh` folder. An operator row for a path below `~/.ssh/` or `~/.aws/`, or for `~/.netrc`, `~/.docker/config.json` or `~/.config/gh/hosts.yml`, follows the same rule. A broader row, such as `~/.docker/*` or `*/.ssh/*`, does not, and neither does a row that reaches the folder by another path, such as the real folder behind a linked `~/.ssh`.
- `gh auth status` is the only `gh auth` command with an exception; `--show-token` or `-t` voids it. `gh auth login`, `switch`, `refresh`, `logout`, `setup-git` and `token` have no exception. `gh alias`, `extension`, `config`, `completion` and `copilot` have no exception. `gh codespace` and `gh skill` have none either, because both copy whole directories and `gh codespace` passes flags to `ssh` and `scp`; add an operator row for a subcommand you use, such as `gh codespace list`. An operator row opens its files whatever the arguments are. Add no row for `gh codespace cp`, `gh codespace ssh`, `gh skill install`, `gh skill publish`, or for `gh codespace` or `gh skill` alone. The ban covers every alias, such as `gh cs`, `gh skills` and `gh skill add`.
- The file tools open no path below `/.vol/`, `/.nofollow/` or `/.resolve/`, protected or not.
- A flag before the subcommand voids the exception, as in `gh -R <repo> pr list`; `pnpm -r install`, `npm --silent ci` and `git --no-pager fetch` get no exception. The directory flags are permitted: `git -C`, `yarn -C`, `pnpm -C`, `--dir` and `--prefix`, and `npm --dir` and `--prefix`. They work for built-in exceptions only, and only as separate words: `--dir=<path>` before the subcommand voids the exception. An operator row must match the command from its first word, so `pnpm -C <path> test:integration` does not match a `pnpm test:integration` row. The row can hold the flag and the path, as in `pnpm -C /work/app test:integration`.
- `-p`, `--patch`, `-v`, `--verbose`, `-i`, `--interactive`, `-e` and `--edit` void only the exception for tracked files.
- Flags that run a program or set config void the whole git exception: `--exec`, `--upload-pack`, `--receive-pack` and `--config`. The same flags, and `--template`, void the `gh` exception when they stand after `--` in `gh repo clone`, `gh repo fork` or `gh gist clone`.
- `git rebase -x`, `git ls-remote -u` and `git clone -c`, `-u` or `--template` also void the whole exception. `git -c` also voids it, except for `user.name`, `user.email`, an empty `credential.helper` and `credential.helper=!gh auth git-credential`.
- `yarn add`, bare `yarn`, `npm i` and `pnpm i` have no exception. The operator adds a row for them.
- Built-in and operator exceptions cover the Claude shell only, not the file tools. The OpenCode runner uses `not_secret` and ignores `exceptions`; its package installs run without the home npm config.

### Undo

Set `remove` for the profile in `install.secret_guard`. Run `/usr/bin/python3 maintainer/sdlc.py install --home <home>` from a terminal outside Claude Code. Restart each session. In `deny` mode, deleting `CLAUDE_CODE_SHELL_PREFIX` alone leaves the shell denied, because `require-secret-guard.sh` still denies each command without an active sandbox. `remove` changes the Claude profile only: the OpenCode runner stays guarded on macOS.

### Limits

| Limit | Effect |
|---|---|
| Programs that leave the sandbox at start | `/bin/ps`, `/usr/bin/top`, `/usr/bin/log` and `/usr/bin/sandbox-exec`, plus the browser names `Google Chrome`, `Google Chrome for Testing`, `Chromium` and `chrome-headless-shell` at any path. All of them start outside the sandbox and can read protected files. |
| Another program's sandbox | The wrapper exits 71 inside another program's sandbox, and the command does not run. The file hook keeps working there. It also works when `DEVELOPER_DIR` names a missing directory. |
| Missing tl-relay checkout | When the checkout is missing, for example on an unmounted volume, each shell command exits 127 and does not run. No hook runs, so Claude Code lets Read, Edit, Write, NotebookEdit and Grep open protected files. Mount the volume before starting Claude Code. `Read` deny rules under `permissions.deny` in `settings.json` do not depend on the checkout. |
| Writes in the shell | The shell guard stops reads, deletes, renames and hard links of a protected file. It does not stop a write, so a command can overwrite or append to `.env`. `rm` and `git clean` can delete a protected file. |
| Moved parent directory | A command can move the parent directory of a protected file into a temporary directory. During a git command with an exception, a hook can also swap a parent directory inside the repository. A command can also move a folder with another protected file onto the path of a file that the guard opened. The file is then readable. |
| Content committed to git | The guard does not protect content committed to git; treat a committed secret as exposed. |
| Local edits to a committed env file | The guard leaves the whole file readable, uncommitted values included. Keep local secrets in a file git ignores. |
| Ignore rules | The guard reads the ignore rules in the working tree, so an edit to `.gitignore` changes what it protects. A global ignore file counts too. A commit that adds the file's name also opens it once no rule matches. |
| Hard links that already exist | The guard cannot stop reads through a hard link that already exists under an ordinary name. |
| Other spellings of a path | The exceptions compare names. A composed accent written another way, `%2e` or `/~/` in a `file:` URL and `~user` in a git argument can still name a protected file. |
| Files under the temporary directory | The guard leaves files under `/tmp`, `/var/folders` and `TMPDIR` readable. It ignores a `TMPDIR` that is a link or sits below one, so protected files there stay closed; set `TMPDIR` to the real path. The system links `/tmp` and `/var` are accepted. |
| Package install scripts | A package install script inherits the install exception, so it can read every `.npmrc` file on the machine. |
| Environment variables | The guard does not protect environment variables; any command can read the values the shell exports. |
| Keychain | The guard protects files, not the macOS keychain. `gh` keeps its tokens there, so a command that points `GH_CONFIG_DIR` at an empty folder can read a token in `deny` mode, and the log shows nothing. `block-env-dump.sh` denies the commands that print a token or a keychain password. It reads the command text and knows the common forms only. A call inside a script file, behind a wrapper such as `env`, `time` or `bash -c`, after `then` or `do`, or in backticks passes. `redact-secrets-output.py` then masks a token in the output, but not in an encoded form such as base64, and not an ordinary keychain password. |
| Platforms other than macOS | The guard needs macOS. On Linux, `install` accepts `log` and `deny`. The wrapper then exits 2 for every shell command and every hook, so the session is unusable in both modes. Set `remove` and install from a terminal. |
| OpenCode runner on Linux | The OpenCode runner prints a notice and runs without the guard on Linux. |
| `not_secret` globs | A `*` also matches `/`; a `not_secret` glob does not follow links inside the project. |
| Protected name linking to an ordinary file | The shell can read a protected name that links to an ordinary-named file. |
| Protected file inside `node_modules` | A command can rename a protected file, such as `.env`, out of `node_modules` and read it. |
| Git commands and new protected files | Protected files that arrive during `git rebase`, `git switch` or `git pull` stay closed, so the command can stop half-way. `git add` cannot add a new protected file, even when a tracked link points to it or `git add -N` lists it. |
| Edited protected files that git tracks | Git commands cannot read a tracked protected file whose content neither the index nor the last commit holds. That covers an edited key file, a key file in a merge or rebase conflict, a key file that a line-ending rule, a clean filter or LFS changes, and a stat-dirty file in such a repository. `git add`, `git stash`, `git switch`, `git checkout`, `git merge --abort` or `git rebase --abort` then stops with `Operation not permitted` or a fatal error; finish that step outside Claude Code. A readable committed env file is not affected. Whether a git command opens a file also shows whether its content matches a blob that git holds. |
| Chained install | In `deny` mode, when `~/.npmrc` holds a literal credential, the guard withholds the home npm config from `pnpm install && pnpm build`, so the command loses its registry lines. |
| Credential written after the check | The guard judges an `.npmrc` or the Docker config when a command starts. A command that is already running, or a hard link made earlier, can read a credential that a login writes to that file later. |
| Credential forms the guard misses | In an `.npmrc`, the guard looks for `_auth`, `_authToken`, `_password`, a user in a `//` URL and a private key. It opens a file that holds a credential in another form, such as a token in a URL path or a proxy value without a scheme. |
| Docker credential forms the guard misses | In `~/.docker/config.json`, the guard looks for a value under `auth`, `password`, `identitytoken`, `registrytoken` or `HttpHeaders`, an entry of `auths` that is not empty, an `@` in a proxy value, a user in a `//` URL and a private key. A leftover `HttpHeaders` entry without a secret closes the file too. It opens a file that holds a credential in another form, such as a plugin setting. When the file stays closed, `docker` loses its context and `testcontainers` stops; move the credential to a credential store with `credsStore`. |
| A typo in `secret-guard.json` | The typo stops every guarded command and hook; repair the file in an editor outside Claude Code. |
| Links in an unlistable directory | The guard cannot list the tree, so a link inside a protected home directory stays readable. |
| Very many links in a protected home directory | The profile names each different link target. About 1000 of them make it too long for a command line, and `git` and `gh` commands with an exception then stop with `Argument list too long`. |
| Links to the home directory or above | A link to the home directory or an ancestor stays readable. |
| `file:` dependencies | A `file:` dependency on a directory holding a protected file fails: the package manager reads it outside `node_modules`. A tarball or registry package installs. |
| Trusted project settings | Claude Code reads project and local settings above user settings. A trusted project's `.claude/settings.json` or `.claude/settings.local.json` `env` overrides the guard. |
| Guard override keys | `CLAUDE_CODE_SHELL_PREFIX`, `TL_RELAY_GUARD_MODE`, `TMPDIR`, `TL_RELAY_HOME` and `HOME` in that `env` weaken the guard. |
| Settings file | In `deny` mode a guarded session cannot write `<home>/secret-guard.json` directly. Renaming its parent directory still gets around this. A new row applies at once, so review changes to that file. |
| Other writable guard files | A guarded session can still write the guard scripts, the profile's `settings.json` and `tl-relay.yaml`. |
| yarn 1 below the home directory | yarn 1 reads `.npmrc` in each parent directory, so it fails below the home directory when `~/.npmrc` stays closed. In Claude, remove the literal credential or add an operator row. For OpenCode, put the worktree outside the home directory. |
| Programs that git starts | Git hooks and `core.sshCommand` inherit the git exception, and the `gh` exception when `gh` runs git. |
| Other logins | Commit signing with an SSH key file, `gh pr checkout` over SSH and `~/.netrc` logins need an operator row or an agent. |
| `sudo` | `sudo` does not start in the sandbox. |
| OpenCode login database | OpenCode can read its own login database. |
| `deny` mode and Grep | In `deny` mode the guard denies the Grep tool for every path; use `grep` in the shell instead. |
| `log` mode and Grep | In `log` mode the Grep tool runs, and the guard records the call. |
| Dropped profile | A profile dropped from `install.secret_guard` without `remove` stays guarded, and the guardrail check stops comparing it. |
| Drop a profile | Set `remove`, install, then drop the entry. |
| `remove` and a chained prefix | `remove` keeps a `CLAUDE_CODE_SHELL_PREFIX` that chains another program with the guard script and deletes the mode; the guard then denies. Edit that value by hand. |
| `remove` and `TL_RELAY_HOME` | `remove` leaves `TL_RELAY_HOME` in the profile's `env`. |

## Shared checkouts

`guard-shared-checkout.py` denies a Git command that can lose uncommitted work in a checkout that several sessions share. List each checkout in `<home>/tl-relay.yaml`:

```yaml
protected_checkouts:
  - /path/to/shared/checkout
```

The hook reads the list for each risky command, so a new path needs no `install`. Without a list the hook does nothing.

| Command | Denied | Allowed |
|---|---|---|
| `git stash` | Every other action | `list`, `show` |
| `git restore` | Any restore that writes files | `--staged` alone |
| `git checkout` | With paths, `-f`, `-p`, `--ours` or `--theirs` | A branch switch |
| `git switch` | `-f`, `--discard-changes` | A branch switch |
| `git reset` | `--hard`, `--merge` | Any other reset |
| `git clean` | Any clean that deletes | `-n`, `--dry-run` |
| `git commit` | Always | |
| Any Git command | `--autostash` | `pull --ff-only`, `fetch`, `merge --ff-only` |

- The hook follows `cd`, `git -C`, variables and the `.sh` files that the command sources. A worktree has its own top folder, so the table does not apply to it.
- All worktrees of a repository share one stash list. In a worktree of a listed checkout, the hook therefore denies `git stash pop`, `drop`, `clear` and `branch`, which delete a stash. Every other command runs there, `git stash push` and `git stash apply` included. For these four actions, a session in such a worktree counts as standing in the listed checkout.
- When the folder is not clear, the hook denies the command if it names a listed checkout or the session stands in one. A path counts in any spelling: absolute, relative, with `~` or a variable, through a symlink, or as a pattern such as `*/`. A `cd` to a folder that does not exist is not clear either. The reason asks for an absolute path or a simpler command. A `git checkout` of a word that the hook cannot read counts as a checkout of files.
- When the list cannot be read, the hook denies the commands of the second column in every repository and names the error. A command that cannot be parsed, and a `git checkout` of one word in an unclear folder, still run then.

Limits. The hook reads the command text once, from top to bottom, and does not run it:

- **Not followed:** a script that runs as its own program, `eval`, `bash -c`, `bash <<E`, `find -exec`, a command inside `trap`, an alias, `$(…)` in the body of a heredoc, and a runner other than `builtin`, `command`, `env`, `exec`, `nice`, `nohup`, `sudo`, `time`, `timeout` and `xargs`. `command` and `time` with an option or `--`, and `/usr/bin/time`, are not followed either. `env -C` is ignored.
- **Branches and functions:** both sides of an `if` count as run, in text order. The body of a function counts where it is written, not where it is called. A function that hands `"$@"` to `git` passes, and so does one written as `function name {`.
- **Variables:** a Git command in an array passes. So does a Git action in a variable, such as `A=stash; git $A`. The hook can deny it only when it knows the value as one plain word and a risky word follows the first `git`, as in `git status; A=stash; git $A`. A value with a space, such as `A="reset --hard"`, a loop variable and `A=$(…)` pass.
- **Sourced scripts:** the hook reads one only when the command itself holds `git` and a word such as `stash` or `commit`.
- **Folders:** a loop over the output of a command, such as `ls <parent> | while read -r d`, passes when the text names no listed checkout. A `cd` that fails is noticed only when the session stands in a listed checkout, and not when the command also holds a word such as `mkdir`, `cp` or `init`.
- **Other Git commands:** `rm -f`, `merge --abort`, `rebase --abort`, `checkout -m`, `switch -m`, `checkout-index -f` and `read-tree --reset -u` are allowed, and so are shortened options such as `reset --har`. `git -c rebase.autoStash=true` and the same setting in a Git config pass. Outside the top folder of the checkout, a lone `--git-dir` or `GIT_DIR` passes too, except for `git stash pop`, `drop`, `clear` and `branch`. `declare -x GIT_DIR=…` is not followed.
- **Stashes:** `git reflog delete`, `git reflog expire` and `git update-ref -d` on `refs/stash` pass. In a worktree, so do an action in a variable whose value the hook does not know, a command that the hook cannot parse, and a stash command in a worktree that the same command adds. A stash command in an unclear folder also passes when the known start of its `git -C` path is outside the listed checkout, as in a loop over worktrees. It passes as well when the command names only worktrees and the session stands in neither. `git stash apply` can bring the changes of another session into the worktree, but the stash stays.
- **Quoting:** `$'it\'s'` is read wrongly, so a command with it can pass or be denied without cause.
- **Time:** when Git takes over 5 seconds to answer, the command runs.

Each entry of the list must be the top folder of the checkout, or a symlink to it. A relative path counts as a list that cannot be read. For any other wrong entry, such as a subfolder, the hook denies a command only when its folder is not clear, and it names a path in the entry or the session stands there. The hook does not report such an entry.

## Commit guard

`guard-commits.py` checks `git commit`, `git push`, `gh pr create` and `gh pr edit` in the repositories of one GitHub owner. Set the values in `<home>/tl-relay.yaml`:

```yaml
commit_guard:
  owner: acme-org
  ticket_prefix: ABC
  cherry_pick_prefix: "[CP]"
  other_subjects: [acme-ui]
  epic_titles: [acme-shop]
  protected_branches: ["release/*"]
  translations: ["app/i18n/*.json"]
  local_folders: [_notes]
  denied_texts:
    "_notes/*": [plans/drafts/]
```

The hook reads the values for each command it checks, so a change needs no `install`. Without the block the hook does nothing. Only `owner` is required.

| Key | The hook denies |
|---|---|
| `owner` alone | A block of three comment lines, or three or more comment lines above a tenth of the added code lines. A path below `/Users/<name>/` or `/Volumes/` in an added line. A PR description with such a path, `.npmrc`, "locally", "this machine", "worktree", a `claude.ai` link or an AI credit |
| `ticket_prefix` | A commit subject or PR title that does not start with `ABC-<id>: `, or that has 72 characters or more. A commit message of more than one line |
| `cherry_pick_prefix` | A cherry-pick PR into a protected branch without the prefix. A cherry-pick has a branch that ends in `-cp`, `(CP ` in the title, or the word at the start of the description |
| `epic_titles` | In a repository on the list, a PR title that does not start with `[ABC-<epic>] ABC-<id>: `. The epic does not count in the 72 characters. Commit subjects keep the `ticket_prefix` format |
| `protected_branches` | A push to a branch that matches a pattern |
| `translations` | A commit that changes the value of an existing key |
| `local_folders` | A PR description that names the folder, unless the repository tracks it |
| `denied_texts` | A commit that adds a line with one of the texts to a file that matches the pattern |

- `other_subjects` turns the `ticket_prefix` and `cherry_pick_prefix` rows off for a repository. The cherry-pick prefix and a final `(#<number>)` do not count in the 72 characters.
- In a pattern, `*` also matches `/`.
- The hook repeats the `git add` of the command on a temporary index, so it sees the content of the commit. The real index does not change.
- Comment directives, such as `eslint-disable`, and files below a `generated` folder do not count as comments.
- During a merge, a cherry-pick, a revert or a rebase, the hook does not check a commit.
- When the block is wrong, the hook denies the four commands in every repository and names the key.

Limits. The hook reads the command text like the shared checkout guard, and has the same limits. It also does not see a file that the command itself writes, a text in a variable, or the message that `git cherry-pick` keeps.

## Command guard

`guard-commands.py` checks shell commands in every repository, the Postman tool `patchCollection`, and the artifact tools `publish_files` and `publish_version`. Set the values in `<home>/tl-relay.yaml`:

```yaml
command_guard:
  limited_tests: [vitest, jest]
  max_workers: 2
  repo_scripts:
    acme-app: [lint, "format:*"]
  confirm: ["acme-cli --yes"]
  accounts:
    acme-org: work-user
  worktree_root: ~/worktrees
  keep_worktrees: [acme-tool]
  lint_before:
    acme-cli conf push: /path/to/lint.py
  page_switches: true
```

The hook reads the values for each command, so a change needs no `install`. Without the block the hook does nothing, and an empty block `{}` turns on only the checks without a key.

| Key | The hook acts on | Answer |
|---|---|---|
| `limited_tests` | A run of the program without `nice -n 19`, or without a flag that limits the workers, such as `--maxWorkers=2` or `--runInBand` | Denies |
| `max_workers` | A higher number of workers. The default is 1, and a percentage counts as no limit | Denies |
| `repo_scripts` | A package script that matches a pattern, in the repository with that name in the `origin` URL | Denies |
| `confirm` | A command with the program and the flag | Asks the operator. In a subagent it denies, because nobody can answer there |
| `accounts` | `gh` without `GH_TOKEN`, or with the token of another account than the one of the repository owner | Denies |
| `worktree_root` | `git worktree add` with a target outside this folder | Denies |
| `keep_worktrees` | `git worktree remove` in a repository with that name in the `origin` URL | Denies |
| `lint_before` | A command that starts with the key. The hook runs the Python script on each argument that is an existing path | Denies when the script exits with a code other than 0, and shows its output |
| `page_switches` | A published `index.html` that has no script to set the theme, or none to set the language. The hook also reads the `.js` files of the same call | Denies |
| `accounts` | The delete of a remote branch that has an open pull request. The hook asks GitHub, with the token of the account | Denies. When GitHub does not answer, the same as `confirm` |
| None | `git worktree remove` with `--force` | Denies |
| None | A `docker` command that deletes volumes: `volume rm`, `volume prune`, `compose down -v` and `system prune --volumes` | The same as `confirm` |
| None | `patchCollection` with `variable`, which replaces the whole variable list | The same as `confirm` |

- The hook reads the scripts of the nearest `package.json`, so `npm test` counts as the program that the script runs.
- It follows `npx`, `corepack`, `node`, `yarn`, `npm` and `pnpm` with a folder option, and runners such as `env`, `timeout` and `xargs`.
- A program also matches a folder in its path, so `node tools/acme-cli/bin/cli.mjs --yes` counts as `acme-cli`.
- For `accounts`, the owner comes from `-R`, a GitHub URL, an `api repos/…` path or the `origin` of the folder. An owner that the table does not list passes. Without an owner, as in `gh search`, any token passes and a missing token is denied.
- The hook knows the account only from `$(gh auth token -u <account>)`, also through a variable or `export`. Any other token passes. `gh auth`, `gh config`, `gh --version` and `--help` need no token.
- The branch check covers `git push --delete`, `git push origin :<branch>` and `gh api -X DELETE …/git/refs/heads/<branch>`. It passes a command that names `MERGED` outside `echo` and `printf`, as in `[ "$STATE" = MERGED ] && git push origin --delete <branch>`.
- `lint_before` also runs for a dry run. When the path is in a variable that the hook cannot read, the lint does not run. A question from `confirm` for the same command says so.
- Commands that run no test pass, such as `vitest list` and `jest --listTests`.
- When the block is wrong, the hook denies commands that name `yarn`, `npm`, `npx`, `pnpm`, `vitest`, `jest`, `gh`, `worktree`, `push`, `docker` or `docker-compose`, and names the key.

Limits. The page check looks for `data-theme` and for a `lang` attribute that a script sets. It does not press the buttons, and it does not check `edit_version`. For a command, the hook reads the text once and does not run it. It does not see a script that runs as its own program, `eval`, `bash -c`, a package that `--filter` selects from another folder, or a worker limit in the test config. It does not check the account of `git push` and `git fetch`, and a worktree target or a branch in an unknown variable passes. It does not see `rm -rf` on a worktree, or a volume that a Docker client other than the command line deletes.

## Configuration

Config has two layers.

| Layer | File | Holds |
|---|---|---|
| Repository | `maintainer/tl-relay.yaml` | `apiVersion` and `kind` only |
| Local | `<home>/tl-relay.yaml` | Workspace root (`project.root`), Claude config directories (`install`), the shared checkouts (`protected_checkouts`), the commit rules (`commit_guard`), the command rules (`command_guard`), neutrality patterns, and the `operator_language` that `retro` reads |

`<home>` is `$TL_RELAY_HOME`, else the default home `~/.tl-relay`. `sdlc.py`, `install` and `retro` find the home this way. The guardrail hooks take it from `TL_RELAY_HOME` and use no default home. Choose it with `install --home`, which writes `TL_RELAY_HOME` into each user `settings.json`.

The public skills read `.tl-relay/config.yaml` in the workspace, never the local config. The publish command and the ticket comment template live there. The local config keeps only what the maintainer tooling reads. `maintainer/tl-relay.example.yaml` shows the template.

## Upgrading from the old layout

- Move design pages from `_knowledge/designs/<handle>/` into `<state_dir>/<workspace>/designs/<handle>/` before the next publish.
- Move publish and run state from `.tl-relay/designs/<handle>/` into the same directory.
- Move the contents of each old folder below, subfolders included, into `<state_dir>/<workspace>/`:
  - `_knowledge/plans/specs/` to `specs/`
  - `_knowledge/plans/implementation/` to `plans/`
  - `_knowledge/plans/lld/` to `plans/lld/`
  - `_knowledge/plans/audits/` to `audits/`
  - `_knowledge/hlds/` to `hlds/`
  - A `CLAUDE.md` "Skill output targets" section keeps these old paths instead.
- Delete `.tl-relay/sdd/` at each repo and worktree root once no run is in progress. `run-plan` cannot resume those runs.
- Set `knowledge_dir` if the workspace has a hub.

## Commands

Run each command as `/usr/bin/python3 maintainer/sdlc.py <command>`. `maintainer/sdlc.py <command> --help` lists the arguments.

| Command | Action |
|---|---|
| `install [--dry-run] [--home <dir>] [--git-hook]` | Register the hooks |
| `check-neutral [--repo <path>] [--range <rev-range> \| --tag-object <tag>]` | Fail when a committed file matches a local neutrality pattern |

## Maintainer skills

| Skill | Use |
|---|---|
| [`write-skill`](skills/write-skill/SKILL.md) | Authors or revises a skill, with baseline runs and trigger prompts as proof |
| [`retro`](skills/retro/SKILL.md) | Reads the day's interactive sessions and writes lessons and feedback memories that cut routine questions |

The public skills are listed in the [root README](../README.md).

## Retro schedule

`retro` runs headless at 22:00 from a launchd agent. Save the plist below as `~/Library/LaunchAgents/<label>.plist`. Then run `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist`.

Replace each placeholder with an absolute path or a name. launchd expands neither `~` nor `$HOME`.

| Placeholder | Value |
|---|---|
| `<label>` | The job name, such as `com.<you>.tl-relay-retro` |
| `<claude>` | The output of `command -v claude` |
| `<home>` | The maintainer home, the value of `TL_RELAY_HOME` |
| `<config>` | The Claude config folder, the value of `CLAUDE_CONFIG_DIR` |
| `<user>` | The output of `id -un`. Without `USER`, `claude` cannot read its login and prints `Not logged in`. |
| `<node-bin>` | The folder of `command -v node`. Hooks run `node`, and launchd does not load your shell profile. |
| `<workdir>` | `<home>`. When `<home>` sits on an external volume, use your home folder instead. |
| `<log>` | `<home>/launchd.log`. When `<home>` sits on an external volume, use `<your home folder>/Library/Logs/tl-relay-retro.log`. |

On an external volume, launchd exited with code 78 before it opened `<home>/launchd.log` or entered `<home>`. Keep both on the internal disk.

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string><label></string>
  <key>ProgramArguments</key>
  <array>
    <string><claude></string>
    <string>-p</string>
    <string>/retro</string>
    <string>--model</string>
    <string>opus</string>
    <string>--allowedTools</string>
    <string>Read Glob Grep Bash Write Edit</string>
  </array>
  <key>WorkingDirectory</key><string><workdir></string>
  <key>StandardOutPath</key><string><log></string>
  <key>StandardErrorPath</key><string><log></string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>TL_RELAY_HOME</key><string><home></string>
    <key>CLAUDE_CONFIG_DIR</key><string><config></string>
    <key>USER</key><string><user></string>
    <key>LOGNAME</key><string><user></string>
    <key>PATH</key><string><node-bin>:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin</string>
  </dict>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>22</integer>
    <key>Minute</key><integer>0</integer>
  </dict>
</dict>
</plist>
```

launchd runs a missed job at the next wake when the Mac sleeps through 22:00. Run `launchctl kickstart gui/$(id -u)/<label>` once to test it, then check `<home>/retro/reports/` and `<log>`. To listen while you work, run `/retro listen` in a session.

`retro` detects corrections and recommended options from English words. To add words in another language, write `<home>/retro/patterns.json`. Each key takes a list of literal words that `retro` adds to the English ones:

```json
{
  "recommended": ["<word>"],
  "correction_prefix": ["<word>"],
  "correction_rule": ["<phrase>"]
}
```

`correction_prefix` words count only at the start of a message. `digest.py run` exits 2 on an unknown key or a value that is not a list of strings.

## Tests

From the checkout root, the first command skips up to four slow test groups when the diff from `origin/main` leaves their inputs untouched. `--all` runs every suite:

```sh
/usr/bin/python3 skills/tests/run_tests.py
/usr/bin/python3 skills/tests/run_tests.py --all
```

Copy `maintainer/ci/stub-claude` to a folder first on `PATH` as `claude`, and set `CLAUDE_STUB_LOG` to an empty file. No suite may call the real `claude`, so the log stays empty.

`run_tests.py` runs every suite in one pool, one unit per Python test method and one unit per shell suite. Without `--all`, it skips `test_final_run` and `test_triggers` when the diff from `origin/main` touches none of their inputs. Without `--all`, it skips `skills/write-contract/scripts` when the diff touches nothing under `skills/write-contract/`, and `maintainer/runtime/tests` when it touches nothing under `maintainer/`. A diff that changes `skills/tests/run_tests.py` itself disables those two directory skips. `--all` disables every skip. Nothing skips when `run_tests.py` cannot resolve `origin/main`. The repository has no CI, so run `--all` before a merge.

## Trigger suite

`skills/tests/run-triggers.sh` runs each prompt in `skills/tests/prompts/` against a real `claude` and checks which skill loads. It stays a separate local run. `TL_RELAY_TRIGGER_AGENT`, `TL_RELAY_TRIGGER_PROMPTS` and `TL_RELAY_TRIGGER_TIMEOUT` override the agent, the prompt folder and the per-prompt timeout.

## Pre-push gate

`install --git-hook` writes the `pre-push` hook. It runs `maintainer/skills/write-skill/scripts/final_run.py check` from the main checkout before every push. The write-skill records live at `<git common dir>/tl-relay/final-run.jsonl`.

## Neutrality

The repository holds the core only: no organisation names and no runtime data. The names to keep out live in `neutrality.patterns` of the local config, so the list itself never lands in the repository. Run `maintainer/sdlc.py check-neutral` before each push. It exits 0 when no committed file matches.
