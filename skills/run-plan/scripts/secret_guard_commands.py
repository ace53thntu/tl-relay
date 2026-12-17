import os, re, shlex, sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secret_guard
from secret_guard import GuardError, Settings

WRAP_PREFIX = ("trap '__cc_rc=$?; [ \"$__cc_rc\" -eq 0 ] || printf \"\\n[exit code %s]\\n\" \"$__cc_rc\"; "
               "exit 0' EXIT\n{ ")
WRAP_SUFFIX = "\n}; __cc_rc=$?; [ \"$__cc_rc\" -eq 0 ] || printf '\\n[exit code %s]\\n' \"$__cc_rc\""
EVAL_TAILS = (["<", "/dev/null", "&&", "pwd", "-P", ">|"], ["&&", "pwd", "-P", ">|"])
TOKEN_PREFIX = re.compile(r"\AGH_TOKEN=\$\(gh auth token -u [A-Za-z0-9][A-Za-z0-9-]*\) ")
OPERATOR_CHARS = frozenset("();<>|&")
PATH_UNSAFE = frozenset("*?[]{}!")
MAX_ROOTS = 5
ALLOWED_GIT_CONFIG = ("user.name=", "user.email=")
ALLOWED_GIT_HELPERS = ("credential.helper=", "credential.helper=!gh auth git-credential")
PATH_OPTIONS = {"git": ("-C",), "pnpm": ("-C", "--dir", "--prefix"), "yarn": ("-C",), "npm": ("--dir", "--prefix")}
PREVIEW_LONG = ("patch", "verbose", "interactive", "edit")
PREVIEW_SHORT = "pvie"
EXEC_LONG = ("exec", "upload-pack", "receive-pack", "config")
EXEC_SHORT = {"clone": "cu", "ls-remote": "u", "rebase": "x"}


class Grant(NamedTuple):
    opened: Tuple[str, ...]
    delete: bool


class Rule(NamedTuple):
    npm: bool = False
    remote: bool = False
    gh: bool = False
    tracked: bool = False
    delete: bool = False
    bare: bool = False


EMPTY = Grant((), False)
RULES: Dict[Tuple[str, ...], Rule] = {
    ("pnpm", "install"): Rule(npm=True),
    ("pnpm", "add"): Rule(npm=True),
    ("yarn", "install"): Rule(npm=True),
    ("npm", "ci"): Rule(npm=True),
    ("npm", "install"): Rule(npm=True),
    ("git", "push"): Rule(remote=True, gh=True),
    ("git", "fetch"): Rule(remote=True, gh=True),
    ("git", "ls-remote"): Rule(remote=True, gh=True),
    ("git", "clone"): Rule(remote=True, gh=True),
    ("git", "pull"): Rule(remote=True, gh=True, tracked=True),
    ("git", "add"): Rule(tracked=True),
    ("git", "commit"): Rule(tracked=True),
    ("git", "switch"): Rule(tracked=True),
    ("git", "checkout"): Rule(tracked=True),
    ("git", "stash"): Rule(tracked=True),
    ("git", "merge"): Rule(tracked=True),
    ("git", "rebase"): Rule(tracked=True),
    ("git", "worktree", "add"): Rule(tracked=True),
    ("git", "clean"): Rule(delete=True),
    ("git", "worktree", "remove"): Rule(delete=True),
    ("rm",): Rule(delete=True),
    ("gh", "api"): Rule(gh=True),
    ("gh", "browse"): Rule(gh=True),
    ("gh", "cache"): Rule(gh=True),
    ("gh", "issue"): Rule(gh=True),
    ("gh", "label"): Rule(gh=True),
    ("gh", "org"): Rule(gh=True),
    ("gh", "pr"): Rule(gh=True),
    ("gh", "project"): Rule(gh=True),
    ("gh", "release"): Rule(gh=True),
    ("gh", "repo"): Rule(gh=True),
    ("gh", "ruleset"): Rule(gh=True),
    ("gh", "run"): Rule(gh=True),
    ("gh", "search"): Rule(gh=True),
    ("gh", "secret"): Rule(gh=True),
    ("gh", "status"): Rule(gh=True),
    ("gh", "variable"): Rule(gh=True),
    ("gh", "workflow"): Rule(gh=True),
    ("gh", "auth", "status"): Rule(gh=True, bare=True),
}


def _unwrap(command: str) -> str:
    if command.startswith(WRAP_PREFIX) and command.endswith(WRAP_SUFFIX):
        return command[len(WRAP_PREFIX):-len(WRAP_SUFFIX)]
    return command


def extract_command(text: str) -> Optional[str]:
    if not text.startswith("source "):
        return _unwrap(text)
    start = text.find("eval ")
    while start != -1:
        try:
            words = shlex.split(text[start + 5:])
        except ValueError:
            words = []
        for tail in EVAL_TAILS:
            if len(words) == len(tail) + 2 and words[1:-1] == tail and words[-1].startswith("/"):
                return _unwrap(words[0])
        start = text.find("eval ", start + 1)
    return None


def _split(command: str) -> Optional[List[str]]:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        lexer.commenters = ""
        return list(lexer)
    except ValueError:
        return None


def _is_operator(token: str) -> bool:
    return all(char in OPERATOR_CHARS for char in token)


def _plain_path(token: str) -> bool:
    return bool(token) and not token.startswith(("-", "~")) and not PATH_UNSAFE & set(token)


def _absolute(path: str, base: str) -> str:
    return os.path.normpath(os.path.join(base, path))


def target_roots(command: str, cwd: str) -> List[str]:
    try:
        words = shlex.split(command)
    except ValueError:
        words = []
    candidates = [cwd]
    if len(words) > 2 and words[0] == "cd" and words[2] == "&&":
        candidates.append(_absolute(words[1], cwd))
    candidates += [word for word in words if word.startswith("/")]
    roots: List[str] = []
    for path in candidates:
        root = secret_guard.git_root(path)
        if root is not None and root not in roots:
            roots.append(root)
    return roots[:MAX_ROOTS]


def _abbreviates(option: str, names: Sequence[str]) -> bool:
    name = option[2:].split("=", 1)[0]
    return len(name) > 0 and any(full.startswith(name) for full in names)


def _option_scan(args: Sequence[str], long_names: Sequence[str], short_letters: str) -> bool:
    for arg in args:
        if arg == "--":
            return False
        if arg.startswith("--") and _abbreviates(arg, long_names):
            return True
        if arg.startswith("-") and not arg.startswith("--") and any(char in short_letters for char in arg[1:]):
            return True
    return False


def _git_prefix(tokens: List[str], base: str) -> Optional[Tuple[List[str], str]]:
    workdir = base
    index = 1
    while index < len(tokens) and tokens[index].startswith("-"):
        option = tokens[index]
        if index + 1 >= len(tokens):
            return None
        value = tokens[index + 1]
        if option == "-C" and _plain_path(value):
            workdir = _absolute(value, workdir)
        elif option == "-c" and (value in ALLOWED_GIT_HELPERS or value.startswith(ALLOWED_GIT_CONFIG)):
            pass
        else:
            return None
        index += 2
    return tokens[index:], workdir


def _tool_prefix(tokens: List[str], base: str) -> Optional[Tuple[List[str], str]]:
    if tokens[0] == "git":
        return _git_prefix(tokens, base)
    paths = PATH_OPTIONS.get(tokens[0])
    if paths is None:
        return tokens[1:], base
    index = 1
    workdir = base
    while index < len(tokens) and tokens[index].startswith("-"):
        if tokens[index] not in paths or index + 1 >= len(tokens) or not _plain_path(tokens[index + 1]):
            return None
        workdir = _absolute(tokens[index + 1], workdir)
        index += 2
    return tokens[index:], workdir


def _lookup(program: str, rest: Sequence[str]) -> Optional[Tuple[Tuple[str, ...], Rule]]:
    words = [program, *rest]
    for size in (3, 2, 1):
        key = tuple(words[:size])
        if key in RULES:
            return key, RULES[key]
    return None


def _tracked(workdir: str, home: str, settings: Settings) -> Tuple[str, ...]:
    root = secret_guard.git_root(workdir)
    if root is None:
        return ()
    try:
        return tuple(secret_guard.tracked_protected(root, home, settings))
    except GuardError:
        return ()


def _simple(command: str) -> Optional[Tuple[List[str], Optional[str], bool]]:
    command = command.strip()
    prefixed = TOKEN_PREFIX.match(command)
    if prefixed:
        command = command[prefixed.end():]
    if command.endswith(" 2>&1"):
        command = command[:-5]
    if not command or any(char in command for char in "\n\r`$\\"):
        return None
    tokens = _split(command)
    if not tokens:
        return None
    workdir = None
    if tokens[0] == "cd":
        if len(tokens) < 4 or tokens[2] != "&&" or not _plain_path(tokens[1]):
            return None
        workdir = tokens[1]
        tokens = tokens[3:]
    if any(_is_operator(token) or token.startswith(("#", "~")) for token in tokens):
        return None
    return tokens, workdir, prefixed is not None


def grant(command: str, cwd: str, home: str, settings: Settings) -> Grant:
    parsed = _simple(command)
    if parsed is None or not parsed[0]:
        return EMPTY
    tokens, cd_path, prefixed = parsed
    base = _absolute(cd_path, cwd) if cd_path else cwd
    split = _tool_prefix(tokens, base)
    opened: List[str] = []
    delete = False
    if split is not None:
        rest, workdir = split
        found = _lookup(tokens[0], rest)
        if found is not None:
            key, rule = found
            args = rest[len(key) - 1:]
            sub = key[1] if len(key) > 1 else ""
            safe = not (rule.bare and any(arg.startswith("-") for arg in args))
            if tokens[0] == "git" and _option_scan(args, EXEC_LONG, EXEC_SHORT.get(sub, "")):
                safe = False
            if safe:
                home_dir = home.rstrip("/")
                if rule.npm:
                    opened += [home_dir + "/.npmrc", "*/.npmrc"]
                if rule.remote:
                    opened.append(home_dir + "/.ssh/*")
                if rule.gh:
                    opened.append(home_dir + "/.config/gh/hosts.yml")
                if rule.tracked and not _option_scan(args, PREVIEW_LONG, PREVIEW_SHORT):
                    opened += _tracked(workdir, home, settings)
                delete = rule.delete and not prefixed
    for words, opens in settings.exceptions:
        if tuple(tokens[:len(words)]) == words:
            opened += opens
    return Grant(tuple(dict.fromkeys(opened)), delete)
