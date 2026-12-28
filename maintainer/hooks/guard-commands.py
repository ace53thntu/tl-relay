#!/usr/bin/env python3
# PreToolUse: checks test runs, package scripts and writes that need the operator, with the values of command_guard.
import fnmatch
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import urllib.parse

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from runtime import config, shell_git

MANAGERS = {"yarn", "npm", "pnpm"}
FOLDER_FLAGS = {"-C", "--dir", "--cwd", "--prefix"}
MANAGER_VALUES = FOLDER_FLAGS | {"--filter", "-F", "-w", "--workspace"}
RUNNER_VALUES = {"env": {"-u", "-S", "-C"}, "timeout": {"-k", "-s"}, "xargs": {"-n", "-P", "-I", "-L", "-s", "-d", "-E"},
                 "sudo": {"-u", "-g"}, "exec": {"-a"}, "nohup": set(), "time": set(), "command": set(),
                 "cross-env": set(), "env-cmd": {"-f", "-e", "-r"}}
NODE_VALUES = {"-r", "--require", "--import", "--loader", "--experimental-loader"}
NO_RUN = {"--version", "-v", "--help", "-h", "--listTests", "--showConfig", "--clearCache", "--init"}
WORKERS = re.compile(r"--(?:maxWorkers|max-workers|maxThreads|maxForks|poolOptions\.\w+\.max(?:Threads|Forks))[= ](\S+)")
JEST_WORKERS = re.compile(r"-w[= ]?(\S+)")
ONE_WORKER = re.compile(r"--runInBand|--no-file-parallelism|--fileParallelism[= ]false|--poolOptions\.\w+\.single(?:Thread|Fork)(?:=true)?")
KNOWN = re.compile(r"\b(?:yarn|npm|npx|pnpm|vitest|jest|gh|worktree|docker|docker-compose|push)\b")
SHOWN = 8
TOKENS = ("GH_TOKEN", "GITHUB_TOKEN")
UNKNOWN = "?"
DOCKER_VALUES = {"-H", "--host", "-c", "--context", "--config", "-l", "--log-level"}
COMPOSE_VALUES = {"-p", "--project-name", "-f", "--file", "--profile", "--env-file", "--project-directory", "--parallel", "--ansi", "--progress"}
SWITCHES = {"theme": re.compile(r"""data-theme['"]\s*,|dataset\.theme\s*="""),
            "language": re.compile(r"""['"](?:data-[\w-]*)?lang['"]\s*,|dataset\.\w*lang\w*\s*=|\.lang\s*=[^=]""", re.I)}
BRANCH_API = re.compile(r"/?repos/([^/]+)/([^/]+)/git/refs/heads/(.+)")
GH_LOCAL = {"auth", "version", "help", "completion", "config", "alias", "extension"}
GH_OWNER = re.compile(r"(?:https?://)?(?:api\.)?github\.com[/:](?:repos/)?([\w.-]+)/|/?(?:repos|orgs)/([\w.-]+)(?:/|$)|(?:org|user):([\w.-]+)$")


class Reader(shell_git._Reader):
    def __init__(self, cwd):
        super().__init__(cwd, os.environ)
        self.commands = []
        self.tokens = {}
        self.active = next((UNKNOWN for name in TOKENS if os.environ.get(name)), None)

    def account(self, word, value):
        if value == shell_git.PLACEHOLDER and word.subs:
            texts = self.resolve_all([token for token in word.subs[0] if isinstance(token, shell_git.Word)])
            if [text.rsplit("/", 1)[-1] for text in texts[:3]] != ["gh", "auth", "token"]:
                return UNKNOWN
            user = split_options(texts[3:], {"-u", "--user", "-h", "--hostname"})[0]
            found = user.get("-u") or user.get("--user") or ""
            return UNKNOWN if shell_git.unknown(found) else found
        variable = shell_git.VAR_RE.fullmatch(value)
        if variable:
            return self.tokens.get(variable.group(1) or variable.group(2), UNKNOWN)
        return UNKNOWN if value else None

    def run_command(self, words, allow_source=True):
        texts, token, export = self.resolve_all(words), self.active, False
        for word in words:
            match = shell_git.ASSIGN_RE.match(word.text)
            if match and not word.dropped:
                self.tokens[match.group(1)] = found = self.account(word, match.group(3))
                token = found if match.group(1) in TOKENS else token
            export = export or word.text == "export"
            if export and word.text in TOKENS:
                token = self.tokens.get(word.text)
        if export:
            self.active = token
        if texts:
            self.commands.append((self.cwd, texts, token))
        super().run_command(words, allow_source)


def commands_in(text, cwd):
    try:
        reader = Reader(cwd)
        reader.run_tokens(shell_git.ShellScanner(text).scan(), False)
    except ValueError:
        return [], []
    return reader.commands, reader.calls


def split_options(words, valued):
    values, i = {}, 0
    while i < len(words) and words[i].startswith("-") and words[i] != "--":
        name, _, value = words[i].partition("=")
        if name in valued and not value:
            i += 1
            value = words[i] if i < len(words) else ""
        values[name] = value
        i += 1
    return values, words[i + 1:] if words[i:i + 1] == ["--"] else words[i:]


def nice_level(words):
    match = re.match(r"(?:-n ?|--adjustment[= ]|-)(\d+)(?: |$)", " ".join(words[:2]))
    if not match:
        return 10, words
    return int(match.group(1)), words[1 if re.search(r"\d", words[0]) else 2:]


def package(folder):
    path = pathlib.Path(folder)
    for parent in (path, *path.parents):
        try:
            scripts = json.loads((parent / "package.json").read_text(encoding="utf-8")).get("scripts")
        except FileNotFoundError:
            continue
        except (OSError, ValueError, AttributeError):
            return str(parent), {}
        return str(parent), scripts if isinstance(scripts, dict) else {}
    return folder, {}


def origin(folder):
    url = subprocess.run(["git", "remote", "get-url", "origin"], cwd=folder, stdin=subprocess.DEVNULL,
                         capture_output=True, text=True).stdout.strip()
    return ["", "", *re.split(r"[/:]", re.sub(r"\.git$", "", url.rstrip("/")))][-2:]


def gh_owner(cwd, args):
    values = [arg.split("=", 1)[1] if re.match(r"--(?:repo|owner)=", arg) else value if arg in ("-R", "--repo", "--owner") else ""
              for arg, value in zip(args, [*args[1:], ""])]
    named = next((value for value in values if value), "")
    if not named and args[0] == "repo" and len(args) > 2 and re.fullmatch(r"[\w.-]+/[\w.-]+", args[2]):
        named = args[2]
    if named:
        return "" if shell_git.unknown(named.split("/")[0]) else re.sub(r"^(?:https?://)?github\.com/", "", named).split("/")[0]
    for arg in args[1:]:
        match = GH_OWNER.match(arg)
        if match:
            return next(filter(None, match.groups()))
    if args[0] in ("search", "gist") or args[0] == "api" and not any("{owner}" in arg for arg in args):
        return ""
    return origin(cwd)[0] if cwd and os.path.isdir(cwd) else ""


def folder_of(call):
    folder = call.cwd or ""
    for flag, value in zip(call.options, call.options[1:]):
        if flag == "-C":
            folder = os.path.join(folder, value)
    return folder


def open_pulls(owner, repo, branch, account):
    """Return the numbers of the open pull requests of a branch, or None when GitHub does not answer."""
    def gh(*args, **extra):
        return subprocess.run(["gh", *args], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10, check=True,
                              env={**os.environ, **extra}).stdout.strip()
    try:
        token = gh("auth", "token", "-u", account)
        path = "repos/%s/%s/pulls?head=%s" % (owner, repo, urllib.parse.quote("%s:%s" % (owner, branch), safe=":"))
        return gh("api", path, "--jq", ".[].number", GH_TOKEN=token).split()
    except (OSError, subprocess.SubprocessError):
        return None


def deletes_volumes(args):
    """Tell whether the arguments of docker delete named or anonymous volumes for good."""
    args = split_options(args, DOCKER_VALUES)[1]
    action, rest = args[:1], args[1:]
    if "--help" in rest:
        return False
    if action == ["volume"]:
        return rest[:1] in (["rm"], ["remove"], ["prune"])
    if action == ["compose"]:
        rest = split_options(rest, COMPOSE_VALUES)[1]
        return rest[:1] == ["down"] and bool({"-v", "--volumes"} & set(rest))
    return action == ["system"] and rest[:1] == ["prune"] and "--volumes" in rest


def workers_in(name, args):
    pairs = args + [" ".join(pair) for pair in zip(args, args[1:])]
    if any(ONE_WORKER.fullmatch(arg) or name == "jest" and arg == "-i" for arg in pairs):
        return 1
    found = [WORKERS.fullmatch(arg) or name == "jest" and JEST_WORKERS.fullmatch(arg) for arg in pairs]
    counts = [match.group(1) for match in found if match]
    return int(counts[-1]) if counts and counts[-1].isdecimal() else 0


class Checker:
    def __init__(self, rules):
        self.rules, self.denied, self.asked, self.notes, self.token = rules, [], [], [], None

    def read(self, text, cwd, nice=0, seen=()):
        commands, calls = commands_in(text, cwd)
        self.gated = any("MERGED" in word for _, words, _ in commands if words[0] not in ("echo", "printf") for word in words)
        for folder, words, token in commands:
            self.token = token
            self.command(folder, words, nice, seen)
        for call in calls:
            if self.rules["worktree_root"] and call.args[:2] == ("worktree", "add"):
                self.worktree(call)
            elif call.args[:2] == ("worktree", "remove"):
                self.worktree_removal(call)
            elif call.args[:1] == ("push",):
                self.push(call)

    def worktree(self, call):
        words, target, folder = call.args[2:], "", folder_of(call)
        while words and not target:
            words = split_options(words, {"-b", "-B", "--reason"})[1]
            target, words = (words[0], words[1:]) if words else ("", [])
        path = os.path.join(folder, shell_git.expand_home(target))
        if not target or not os.path.isabs(path) or shell_git.unknown(path):
            return
        root = os.path.realpath(self.rules["worktree_root"])
        if not os.path.realpath(path).startswith(root + os.sep):
            self.denied.append("a worktree goes below %s/, and not to %s" % (self.rules["worktree_root"], target))

    def worktree_removal(self, call):
        if {"-f", "--force", "-ff"} & set(call.args[2:]):
            self.denied.append("`git worktree remove --force` deletes uncommitted work. Run it without --force, and report a worktree "
                               "that Git refuses to remove")
        folder = folder_of(call)
        repo = origin(folder)[1] if self.rules["keep_worktrees"] and os.path.isdir(folder) else ""
        if repo and repo in self.rules["keep_worktrees"]:
            self.denied.append("the worktrees of %s stay, also after a merge" % repo)

    def push(self, call):
        words = call.args[1:]
        names = [word for word in words if not word.startswith("-")][1:]
        if not {"-d", "--delete"} & set(words):
            names = [name[1:] for name in names if name.startswith(":")]
        folder = folder_of(call)
        if names and os.path.isdir(folder):
            owner, repo = origin(folder)
            for name in names:
                self.branch_deletion(owner, repo, name)

    def branch_deletion(self, owner, repo, branch):
        account, branch = self.rules["accounts"].get(owner), re.sub(r"^refs/heads/", "", branch)
        if self.gated or not account or not branch or shell_git.unknown(repo + branch):
            return
        pulls = open_pulls(owner, repo, branch, account)
        if pulls is None:
            self.asked.append("GitHub did not say whether the branch %s of %s still has an open pull request" % (branch, repo))
        elif pulls:
            self.denied.append("the branch %s of %s still has the open pull request #%s, and a delete closes it. Delete it only after a "
                               "test of the state, as in `[ \"$STATE\" = MERGED ] && git push origin --delete %s`" % (branch, repo, ", #".join(pulls), branch))

    def github(self, cwd, args):
        accounts = self.rules["accounts"]
        if not accounts or not args or args[0] in GH_LOCAL or args[0].startswith("--") or {"--help", "-h"} & set(args):
            return
        owner = gh_owner(cwd, args)
        account = accounts.get(owner)
        if self.token == UNKNOWN or owner and not account or self.token and self.token == (account or self.token):
            return
        form = "`GH_TOKEN=$(gh auth token -u %s) gh …`"
        if account:
            self.denied.append("`gh` for %s needs the token of its account: " % owner + form % account)
        else:
            self.denied.append("`gh` needs the token of the account that owns the repository: "
                               + ", ".join("%s for %s" % (form % user, name) for name, user in accounts.items()))

    def command(self, cwd, words, nice, seen):
        while words:
            name = re.sub(r"(?<=.)@.*", "", words[0].rsplit("/", 1)[-1])
            if words[0] in shell_git.SKIPPED or shell_git.ASSIGN_RE.match(words[0]) or name == "corepack":
                words = words[1:]
            elif name == "nice":
                level, words = nice_level(words[1:])
                nice = max(nice, level)
            elif name in RUNNER_VALUES:
                words = split_options(words[1:], RUNNER_VALUES[name])[1][name == "timeout":]
            elif name == "npx":
                words = split_options(words[1:], {"-p", "--package"})[1]
            elif name == "node":
                words = split_options(words[1:], NODE_VALUES)[1]
            elif name in MANAGERS:
                values, words = split_options(words[1:], MANAGER_VALUES)
                folder = next((value for flag, value in values.items() if flag in FOLDER_FLAGS), "")
                cwd = os.path.join(cwd, shell_git.expand_home(folder)) if cwd else None
                words = self.package_command(name, cwd, words, nice, seen)
            elif name == "gh":
                self.github(cwd, words[1:])
                paths = [match for match in map(BRANCH_API.fullmatch, words) if match]
                if paths and re.search(r"(?:-X|--method)[= ]?DELETE\b", " ".join(words), re.IGNORECASE):
                    self.branch_deletion(*paths[0].groups())
                return
            elif name in ("docker", "docker-compose"):
                if deletes_volumes(["compose"] * (name != "docker") + words[1:]):
                    self.asked.append("`%s` deletes Docker volumes, and nothing can restore them" % " ".join(words))
                return
            else:
                self.program(re.sub(r"\.[cm]?js$", "", name), words, nice, cwd)
                return

    def package_command(self, manager, cwd, words, nice, seen):
        action, rest = words[0] if words else "", words[1:]
        if action in ("exec", "dlx", "x"):
            return split_options(rest, set())[1]
        named = action in ("run", "run-script")
        if named:
            rest = split_options(rest, set())[1]
            action, rest = rest[0] if rest else "", rest[1:]
        elif action == "t":
            action = "test"
        if cwd and os.path.isdir(cwd):
            folder, scripts = package(cwd)
            if isinstance(scripts.get(action), str) and (named or manager != "npm" or action == "test"):
                self.script(folder, action, scripts[action], rest, nice, seen)
                return []
        return [] if named or manager == "npm" else [action, *rest]

    def script(self, folder, name, text, args, nice, seen):
        if any(fnmatch.fnmatchcase(name, pattern) for names in self.rules["repo_scripts"].values() for pattern in names):
            repo = origin(folder)[1]
            if any(fnmatch.fnmatchcase(name, pattern) for pattern in self.rules["repo_scripts"].get(repo, [])):
                self.denied.append("the script '%s' covers all of %s. Name the files, as in `yarn eslint <file>` or "
                                   "`npx prettier --write <file>`" % (name, repo))
        if name not in seen:
            extra = " ".join(shlex.quote(arg) for arg in args if arg != "--")
            self.read(text + " " + extra, folder, nice, (*seen, name))

    def lint(self, script, cwd, args):
        paths = [os.path.join(cwd or "", shell_git.expand_home(arg)) for arg in args]
        paths = [path for path in paths if os.path.isabs(path) and os.path.exists(path)]
        if not paths:
            if any(map(shell_git.unknown, args)):
                self.notes.append("The lint did not run, because the hook cannot read the path")
            return
        result = subprocess.run([sys.executable, script, *paths], stdin=subprocess.DEVNULL, capture_output=True, text=True)
        found = result.stdout.splitlines()
        if result.returncode and not found:
            self.denied.append("the lint %s could not run: %s" % (script, result.stderr.strip()[-200:]))
        elif result.returncode:
            more = ["%d more, from `python3 %s <path>`" % (len(found) - SHOWN, script)] if len(found) > SHOWN else []
            self.denied.append("the lint found: " + "; ".join(found[:SHOWN] + more))

    def program(self, name, words, nice, cwd):
        args = words[1:]
        for command, script in self.rules["lint_before"].items():
            program, *action = command.split()
            if program in (name, *words[0].split("/")) and args[:len(action)] == action:
                self.lint(script, cwd, args[len(action):])
        for program, flag in (item.split() for item in self.rules["confirm"]):
            if program in (name, *words[0].split("/")) and flag in args:
                self.asked.append("`%s` with %s writes outside this machine" % (program, flag))
        if name not in self.rules["limited_tests"] or NO_RUN & set(args) or args[:1] in (["list"], ["init"]):
            return
        limit = self.rules["max_workers"]
        missing = ["`nice -n 19` before the command"] * (nice < 19)
        if not 1 <= workers_in(name, args) <= limit:
            missing.append("`--maxWorkers=%d`%s" % (limit, " or fewer" if limit > 1 else ""))
        if missing:
            self.denied.append("a %s run needs %s. Run only the test files that the change needs"
                               % (name, " and ".join(missing)))


def answer(decision, text):
    out = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": "tl-relay: " + text}
    json.dump({"hookSpecificOutput": out}, sys.stdout)


def changes_variables(payload):
    collection = (payload.get("tool_input") or {}).get("collection")
    if isinstance(collection, str):
        try:
            collection = json.loads(collection)
        except ValueError:
            return False
    return isinstance(collection, dict) and "variable" in collection


def page_text(tool_input):
    """Return the text of the page and its scripts that a publish sends, or "" without a readable index.html."""
    files, texts = tool_input.get("files"), []
    if not isinstance(files, list):
        return str(tool_input.get("content") or "")
    files = [item for item in files if isinstance(item, dict) and str(item.get("as")).endswith((".html", ".js"))]
    for item in files:
        try:
            texts.append(pathlib.Path(str(item.get("path"))).read_text(encoding="utf-8", errors="replace"))
        except OSError:
            if item["as"] == "index.html":
                return ""
    return "\n".join(texts) if any(item["as"] == "index.html" for item in files) else ""


def main():
    payload = json.load(sys.stdin)
    page = re.search(r"__publish_(?:files|version)$", str(payload.get("tool_name")))
    postman = str(payload.get("tool_name")).endswith("__patchCollection")
    command = (payload.get("tool_input") or {}).get("command")
    if not os.environ.get("TL_RELAY_HOME") or not (page or (changes_variables(payload) if postman else isinstance(command, str))):
        return
    try:
        rules = config.command_guard(config.load(config.default_repo(), config.default_home()))
    except config.ConfigError as exc:
        if postman or page or KNOWN.search(command):
            answer("deny", "the command guard cannot read its config, so nothing ran. %s" % exc)
        return
    if rules is None:
        return
    checker = Checker(rules)
    if page:
        text = page_text(payload.get("tool_input") or {}) if rules["page_switches"] else ""
        missing = [name for name, pattern in SWITCHES.items() if text and not pattern.search(text)]
        if missing:
            checker.denied.append("the page has no %s switch. Add a button for it, and publish again" % " switch and no ".join(missing))
    elif postman:
        checker.asked.append("`variable` replaces the whole variable list of the collection. Read the current list first, and "
                             "send the old and the new variables together")
    else:
        checker.read(command, payload.get("cwd"))
    if checker.denied:
        answer("deny", "nothing ran. %s." % "; ".join(dict.fromkeys(checker.denied)))
    elif checker.asked and payload.get("agent_id"):
        answer("deny", "nothing ran, because the operator must approve this and a subagent cannot ask. %s. Do not run it in "
               "another form. Report it, and the main session runs it." % "; ".join(dict.fromkeys(checker.asked)))
    elif checker.asked:
        answer("ask", "%s." % ". ".join(dict.fromkeys(checker.asked + checker.notes)))


if __name__ == "__main__":
    main()
