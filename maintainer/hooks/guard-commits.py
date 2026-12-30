#!/usr/bin/env python3
# PreToolUse/Bash: checks commits, pushes and pull request texts in the repositories of commit_guard.owner.
import fnmatch
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from runtime import config, shell_git

EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
COMMIT_VALUES = {"-m", "-F", "-C", "-c", "-t", "--message", "--file", "--reuse-message", "--reedit-message", "--template",
                 "--author", "--date", "--fixup", "--squash", "--trailer", "--cleanup", "--pathspec-from-file"}
PR_VALUES = {"-t": "--title", "-b": "--body", "-F": "--body-file", "-B": "--base", "-H": "--head", "-R": "--repo", "-l": "--label",
             "-a": "--assignee", "-r": "--reviewer", "-m": "--milestone", "-p": "--project", "-T": "--template"}
PUSH_VALUES = {"-o", "--push-option", "--receive-pack", "--exec", "--repo"}
SLASH_CODE = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".java", ".kt", ".swift", ".go"}
HASH_CODE = {".py", ".sh", ".rb"}
DIRECTIVE = re.compile(r"eslint|@ts-|prettier-ignore|istanbul|\b[cv]8 ignore|@vitest|@jest|@type\b|webpack|<reference|noqa|type: ignore|"
                       r"pylint|shellcheck|rubocop|swiftlint|ktlint|nolint|go:|^#!")
MACHINE_PATH = re.compile(r"(?<![\w.}])(?:/Users/(?!runner/|Shared/)[A-Za-z0-9._-]+/|/Volumes/[A-Za-z0-9])")
CHERRY_PICK = re.compile(r"cherry.?pick", re.I)
LOCAL = re.compile(r"\blocally\b|\b(?:this|my) machine\b|\bworktree\b|\.npmrc\b|claude\.ai/|generated with \[?claude|"
                   r"co-authored-by: claude", re.I)
HEREDOC = re.compile(r"([^\n]*)<<-?[ \t]*(['\"]?)(\w+)\2([^\n]*)\n(.*?)\n[ \t]*\3(?=[\s)\"']|$)", re.S)
SHOWN = 5


class Reader(shell_git._Reader):
    def __init__(self, cwd):
        super().__init__(cwd, os.environ)

    def run_command(self, words, allow_source=True):
        start = 0
        while start < len(words) and (words[start].dropped or words[start].text in shell_git.SKIPPED
                                      or shell_git.ASSIGN_RE.match(words[start].text)):
            start += 1
        if start == len(words) or words[start].text.rsplit("/", 1)[-1] != "gh":
            return super().run_command(words, allow_source)
        self.resolve_all(words[:start])
        self.calls.append(shell_git.GitCall(self.cwd, (), {}, ("gh", *self.resolve_all(words[start + 1:]))))


class Repo:
    def __init__(self, call):
        self.cwd, self.options, self.env = call.cwd, call.options, {**os.environ, **call.env}

    def run(self, *args):
        return subprocess.run(["git", "-c", "core.quotePath=false", *self.options, *args], cwd=self.cwd, env=self.env,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace")

    def ask(self, *args):
        result = self.run(*args)
        return result.stdout.strip() if result.returncode == 0 else ""

    def path(self, name):
        return os.path.join(self.top_folder(), self.ask("rev-parse", "--git-path", name))

    def top_folder(self):
        folder = self.cwd
        for flag, value in zip(self.options, self.options[1:]):
            if flag == "-C":
                folder = os.path.join(folder, value)
        return folder


def parse(args, valued):
    options, words, i = [], [], 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            words += args[i:]
            break
        if not arg.startswith("-") or arg == "-":
            words.append(arg)
        elif arg.startswith("--") and "=" in arg:
            options.append(tuple(arg.split("=", 1)))
        elif arg in valued or re.match(r"^-[A-Za-z]+$", arg) and "-" + arg[-1] in valued:
            options.append((arg, args[i] if i < len(args) else ""))
            i += 1
        elif arg[:2] in valued:
            options.append((arg[:2], arg[2:]))
        else:
            options.append((arg, None))
    return options, words


def has_short(flags, letter):
    return any(re.match(r"^-[A-Za-z]*%s" % letter, flag) for flag in flags)


def heredoc(command, opening):
    for match in HEREDOC.finditer(command):
        if re.search(opening, match.group(1) + " " + match.group(4)):
            return match.group(5)
    return ""


def file_text(folder, name):
    try:
        return pathlib.Path(folder, name).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def text_of(name, folder, command, reader):
    if name == "-":
        return heredoc(command, reader)
    written = heredoc(command, r">\s*['\"]?\S*%s(?![\w.-])" % re.escape(os.path.basename(name)))
    return written or file_text(folder, name)


def without_pick_prefix(rules, subject):
    prefix = rules["cherry_pick_prefix"] + " "
    return subject[len(prefix):] if len(prefix) > 1 and subject.startswith(prefix) else subject


def subject_problems(rules, kind, subject, epic=False):
    ticket = re.escape(rules["ticket_prefix"]) + r"-\d+"
    problems, form, rest = [], rules["ticket_prefix"] + "-<id>: ", without_pick_prefix(rules, subject)
    matches = re.match((r"\[%s\] " % ticket if epic else "") + ticket + r": \S", rest)
    if epic:
        form, rest = "[%s-<epic>] %s" % (rules["ticket_prefix"], form), re.sub(r"^\[%s\] " % ticket, "", rest)
    if not matches:
        pick = ", or '%s %s' for a cherry-pick" % (rules["cherry_pick_prefix"], form) if rules["cherry_pick_prefix"] else ""
        problems.append("a %s that does not start with '%s'%s" % (kind, form, pick))
    if len(re.sub(r" \(#\d+\)$", "", rest)) >= 72:
        problems.append("a %s of 72 characters or more, without the cherry-pick prefix" % kind)
    return problems


def has_subject_rule(rules, name):
    return bool(rules["ticket_prefix"]) and name not in rules["other_subjects"]


def check_message(rules, repo, args, command):
    options, _ = parse(args, COMMIT_VALUES)
    parts = [value for name, value in options if name == "--message" or re.match(r"^-[A-Za-z]*m$", name)]
    files = [value for name, value in options if name == "--file" or re.match(r"^-[A-Za-z]*F$", name)]
    if parts == ["$"]:
        parts = [heredoc(command, r"\bcommit\b.*\$\(\s*cat\b")]
    elif any(shell_git.unknown(part) for part in parts):
        parts = []
    elif files:
        parts = [text_of(files[0], repo.top_folder(), command, r"\bcommit\b")]
    lines = [line for line in "\n".join(parts).split("\n") if line.strip()]
    if not lines:
        return []
    extra = ["a commit message of more than one line"] if len(lines) > 1 else []
    return subject_problems(rules, "commit subject", lines[0]) + extra


def repo_name(rules, url):
    match = re.search(r"(?:^|[/:])%s/([\w.-]+?)(?:\.git)?/?$" % re.escape(rules["owner"]), url)
    return match.group(1) if match else None


def tracks(repo, folder):
    return bool(repo and repo.ask("ls-files", "--", ":(top)" + folder))


def local_repo(rules, name):
    folder = os.path.join(rules["workspace"], name)
    return Repo(shell_git.GitCall(folder, (), {}, ())) if rules["workspace"] and os.path.isdir(folder) else None


def check_pull_request(rules, repo, args, branch, command):
    options, words = parse(args, set(PR_VALUES) | set(PR_VALUES.values()))
    if words[:2] not in (["pr", "create"], ["pr", "edit"]):
        return []
    values = {PR_VALUES.get(name, name): value for name, value in options}
    here = repo_name(rules, repo.ask("remote", "get-url", "origin"))
    name = repo_name(rules, values["--repo"]) if "--repo" in values else here
    if not name:
        return []
    title, body, problems = values.get("--title", ""), values.get("--body", ""), []
    if "--body-file" in values:
        body = text_of(values["--body-file"], repo.cwd, command, r"\bpr\b")
    elif body == "$":
        body = heredoc(command, r"\$\(\s*cat\b")
    if title and not shell_git.unknown(title) and has_subject_rule(rules, name):
        problems += subject_problems(rules, "pull request title", title, name in rules["epic_titles"])
        head = values.get("--head") or branch or repo.ask("symbolic-ref", "--short", "-q", "HEAD")
        prefix = rules["cherry_pick_prefix"]
        picked = head.endswith("-cp") or "(CP " in title or CHERRY_PICK.search(body[:200])
        if prefix and picked and protected_branch(rules, values.get("--base") or "") and not title.startswith(prefix + " "):
            problems.append("a cherry-pick title without the '%s ' prefix" % prefix)
    found = [match.group(0) for pattern in (LOCAL, MACHINE_PATH) for match in pattern.finditer(body)]
    source = repo if name == here else local_repo(rules, name)
    found += [folder + "/" for folder in rules["local_folders"] if folder + "/" in body and not tracks(source, folder)]
    if found:
        problems.append("a pull request description with local references (%s)" % ", ".join(dict.fromkeys(found)))
    return problems


def protected_branch(rules, name):
    name = name[len("refs/heads/"):] if name.startswith("refs/heads/") else name
    return name if any(fnmatch.fnmatchcase(name, pattern) for pattern in rules["protected_branches"]) else None


def push_targets(repo, args, branch):
    options, words = parse(args, PUSH_VALUES)
    flags = [name for name, _ in options]
    if "--dry-run" in flags or "-n" in flags:
        return []
    current = branch or repo.ask("symbolic-ref", "--short", "-q", "HEAD")
    if len(words) > 1:
        targets = [word.lstrip("+").split(":")[-1] for word in words[1:]]
        return [current if target in ("HEAD", "@") else target for target in targets]
    if "--tags" in flags:
        return []
    if repo.ask("config", "push.default") in ("upstream", "tracking"):
        return [repo.ask("config", "branch.%s.merge" % current)]
    return [current]


def check_push(rules, repo, args, branch):
    hits = [name for name in (protected_branch(rules, target) for target in push_targets(repo, args, branch)) if name]
    if not hits:
        return []
    return ["a direct push to %s. Push a separate branch and open a pull request into it" % ", ".join(hits)]


def added_lines(repo, base):
    files, name, number = {}, None, None
    for line in repo.run("diff", "--cached", "-U0", "-M", "--no-color", "--no-ext-diff", "--diff-filter=ACMR",
                         "--src-prefix=a/", "--dst-prefix=b/", base).stdout.split("\n"):
        if line.startswith("diff --git "):
            name = number = None
        elif number is None and line.startswith("+++ b/"):
            name = line[6:].rstrip("\t")
            files[name] = []
        elif name and line.startswith("@@ "):
            number = int(re.match(r"@@ -\S+ \+(\d+)", line).group(1))
        elif number is not None and line.startswith("+"):
            files[name].append((number, line[1:].strip()))
            number += 1
    return files


def comment_numbers(suffix, lines):
    found, inside, previous = [], False, None
    for number, text in lines:
        inside = inside and number == previous + 1
        previous = number
        if suffix in HASH_CODE:
            comment = text.startswith("#")
        else:
            opens = text.startswith(("/*", "{/*"))
            comment = inside or opens or text.startswith(("//", "* ", "*/")) or text == "*"
            inside = (inside or opens) and "*/" not in text
        if comment and not DIRECTIVE.search(text):
            found.append(number)
    return found


def check_comments(files):
    problems, total, comments = [], 0, 0
    for name, lines in files.items():
        suffix = pathlib.PurePath(name).suffix
        if suffix not in SLASH_CODE | HASH_CODE or "generated" in pathlib.PurePath(name).parts:
            continue
        numbers = comment_numbers(suffix, lines)
        total += sum(1 for _, text in lines if text)
        comments += len(numbers)
        block = next((n for n in numbers if n + 1 in numbers and n + 2 in numbers), None)
        if block:
            problems.append("a comment block of three lines or more at %s:%d" % (name, block))
    if comments >= 3 and comments * 10 > total:
        problems.append("%d of %d added code lines are comments, over a tenth" % (comments, total))
    return problems


def check_paths(files):
    return ["a machine path at %s:%d" % (name, number)
            for name, lines in files.items() for number, text in lines if MACHINE_PATH.search(text)]


def check_denied_texts(rules, files):
    return ["the text '%s' at %s:%d" % (denied, name, number)
            for name, lines in files.items() for pattern, texts in rules["denied_texts"].items() if fnmatch.fnmatchcase(name, pattern)
            for number, text in lines for denied in texts if denied in text]


def leaves(value, path=""):
    if isinstance(value, (dict, list)):
        items = value.items() if isinstance(value, dict) else enumerate(value)
        return {k: v for key, child in items for k, v in leaves(child, "%s.%s" % (path, key)).items()}
    return {path[1:]: value}


def check_translations(rules, repo, base, files):
    problems = []
    for name in files:
        if not any(fnmatch.fnmatchcase(name, pattern) for pattern in rules["translations"]):
            continue
        try:
            old, new = (leaves(json.loads(repo.run("show", rev + ":" + name).stdout)) for rev in (base, ""))
        except ValueError:
            continue
        problems += ["a changed translation in %s, key %s" % (name, key) for key in old if key in new and new[key] != old[key]]
    if problems:
        problems.append("text that does not fit is a layout problem, so shrink, wrap or grow the box")
    return problems


def check_commit(rules, repo, name, args, adds, command):
    if any(os.path.exists(repo.path(name)) for name in ("CHERRY_PICK_HEAD", "MERGE_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply")):
        return []
    options, words = parse(args, COMMIT_VALUES)
    flags = [name for name, _ in options]
    if "--dry-run" in flags:
        return []
    problems = check_message(rules, repo, args, command) if has_subject_rule(rules, name) else []
    base = "HEAD~1" if "--amend" in flags else "HEAD"
    base = repo.ask("rev-parse", "--verify", "-q", base) or EMPTY_TREE
    with tempfile.TemporaryDirectory() as folder:
        index = os.path.join(folder, "index")
        if os.path.exists(repo.path("index")):
            shutil.copy2(repo.path("index"), index)
        objects = repo.path("objects")
        repo.env.update(GIT_INDEX_FILE=index, GIT_OBJECT_DIRECTORY=folder, GIT_ALTERNATE_OBJECT_DIRECTORIES=os.path.abspath(objects))
        for add in adds:
            repo.run("add", *add)
        if words:
            repo.run("read-tree", "HEAD")
            repo.run("add", "--", *words)
        elif "--all" in flags or has_short(flags, "a"):
            repo.run("add", "-u", ":/")
        files = added_lines(repo, base)
        return problems + check_comments(files) + check_paths(files) + check_denied_texts(rules, files) \
            + check_translations(rules, repo, base, files)


def branch_after(args):
    _, words = parse(args, set())
    created = [args[i + 1] for i, arg in enumerate(args[:-1]) if arg in ("-b", "-B", "-c", "-C")]
    return (created or words or [None])[0]


def calls_in(command, cwd):
    try:
        reader = Reader(cwd)
        reader.run_tokens(shell_git.ShellScanner(command).scan(), True)
    except ValueError:
        return []
    return [call for call in reader.calls if call.args and call.cwd is not None and os.path.isdir(call.cwd)]


def is_checked(call):
    return call.args[0] in ("commit", "push") or call.args[:3] in (("gh", "pr", "create"), ("gh", "pr", "edit"))


def problems_in(rules, calls, command):
    found, adds, branches = [], {}, {}
    for call in calls:
        action, args = call.args[0], call.args[1:]
        repo = Repo(call)
        folder = repo.top_folder()
        if action == "gh":
            found += check_pull_request(rules, repo, args, branches.get(folder), command)
        elif action == "add":
            adds.setdefault(folder, []).append(args)
        elif action in ("checkout", "switch") and "--" not in args:
            branches[folder] = branch_after(args)
        elif action in ("commit", "push"):
            name = repo_name(rules, repo.ask("remote", "get-url", "origin"))
            if name and action == "commit":
                found += check_commit(rules, repo, name, args, adds.get(folder, []), command)
            elif name:
                found += check_push(rules, repo, args, branches.get(folder))
    return found


def deny(text):
    out = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "tl-relay: " + text}
    json.dump({"hookSpecificOutput": out}, sys.stdout)


def main():
    payload = json.load(sys.stdin)
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not re.search(r"\bgit\b[\s\S]*\b(?:commit|push)\b|\bgh\b[\s\S]*\bpr\b", command):
        return
    if not os.environ.get("TL_RELAY_HOME"):
        return
    calls = calls_in(command, payload.get("cwd"))
    if not any(is_checked(call) for call in calls):
        return
    try:
        cfg = config.load(config.default_repo(), config.default_home())
        rules = config.commit_guard(cfg)
    except config.ConfigError as exc:
        deny("the commit guard cannot read its config, so nothing ran. %s" % exc)
        return
    if rules is None:
        return
    rules["workspace"] = (cfg.get("project") or {}).get("root") or ""
    found = problems_in(rules, calls, command)
    if found:
        more = ["%d more" % (len(found) - SHOWN)] if len(found) > SHOWN else []
        deny("nothing ran, because the command holds %s. Fix it and run the command again. If the operator asked for exactly "
             "this, ask them to run it." % "; ".join(found[:SHOWN] + more))


if __name__ == "__main__":
    main()
