import os, re, shlex, sys
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secret_guard
from secret_guard import GuardError, Settings

WRAP_PREFIX = ("trap '__cc_rc=$?; [ \"$__cc_rc\" -eq 0 ] || printf \"\\n[exit code %s]\\n\" \"$__cc_rc\"; "
               "exit 0' EXIT\n{ ")
WRAP_SUFFIX = "\n}; __cc_rc=$?; [ \"$__cc_rc\" -eq 0 ] || printf '\\n[exit code %s]\\n' \"$__cc_rc\""
EVAL_TAILS = (["<", "/dev/null", "&&", "pwd", "-P", ">|"], ["&&", "pwd", "-P", ">|"])
EVAL_PATH = re.compile(r"\A/[A-Za-z0-9._/+@=,-]+\Z")
LEADING = re.compile(r"\A(cd [^\s;&|<>()$`\\'\"]+ && )?(GH_TOKEN=\$\(gh auth token -u [A-Za-z0-9][A-Za-z0-9-]*\) )?")
OPERATOR_CHARS = "();<>|&"
BLANKS = " \t\n"
NOT_PLAIN = "\n\r`$\\"
BRACES = re.compile(r"\{[^{}]*(,|\.\.)[^{}]*\}")
PATH_UNSAFE = frozenset("*?[]{}!")
MAX_ROOTS = 5
MAX_DIRECTORIES = 25
ALLOWED_GIT_CONFIG = ("user.name=", "user.email=")
ALLOWED_GIT_HELPERS = ("credential.helper=", "credential.helper=!gh auth git-credential")
PATH_OPTIONS = {"git": ("-C",), "pnpm": ("-C", "--dir", "--prefix"), "yarn": ("-C",), "npm": ("--dir", "--prefix")}
PREVIEW_LONG = ("patch", "verbose", "interactive", "edit")
PREVIEW_SHORT = "pvie"
EXEC_LONG = ("exec", "upload-pack", "receive-pack", "config")
EXEC_SHORT = {"clone": "cu", "ls-remote": "u", "rebase": "x"}
TOKEN_LONG = ("show-token",)
TOKEN_SHORT = "t"


class Value(NamedTuple):
    separate: str = ""
    attached: str = ""
    longs: Tuple[str, ...] = ()


VALUES: Dict[str, Value] = {
    "git commit": Value("mFCct", "Su", ("message", "file", "reuse-message", "reedit-message", "fixup", "squash",
                                         "author", "date", "template", "cleanup", "trailer", "pathspec-from-file")),
    "git merge": Value("mFsX", "", ("message", "file", "strategy", "strategy-option", "into-name")),
    "git rebase": Value("sX", "", ("strategy", "strategy-option", "onto")),
    "git pull": Value("sXj", "", ("strategy", "strategy-option", "jobs", "depth")),
    "git push": Value("o", "", ("push-option", "repo")),
    "git fetch": Value("j", "", ("jobs", "depth", "deepen", "shallow-since", "shallow-exclude")),
    "git clone": Value("boj", "", ("branch", "origin", "depth", "jobs")),
    "git switch": Value("cC", "", ("create", "force-create")),
    "git checkout": Value("bB", "", ()),
    "git stash": Value("m", "", ("message",)),
    "git worktree add": Value("bB", "", ()),
    "gh auth status": Value("h", "", ("hostname", "jq", "json", "template")),
}


class Tok(NamedTuple):
    text: str
    kind: str
    unquoted: str
    expansion: int


class Grant(NamedTuple):
    opened: Tuple[str, ...]
    delete: bool


class Rule(NamedTuple):
    npm: bool = False
    remote: bool = False
    gh: bool = False
    tracked: bool = False
    delete: bool = False
    target: bool = False


EMPTY = Grant((), False)
GH_COMMANDS = ("agent-task", "api", "attestation", "browse", "cache", "codespace", "discussion", "event", "gist",
               "gpg-key", "issue", "label", "licenses", "org", "pr", "preview", "project", "release", "repo",
               "ruleset", "run", "search", "secret", "skill", "ssh-key", "status", "variable", "workflow")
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
    ("git", "worktree", "remove"): Rule(delete=True, target=True),
    ("rm",): Rule(delete=True),
    ("gh", "auth", "status"): Rule(gh=True),
}
RULES.update({("gh", name): Rule(gh=True) for name in GH_COMMANDS})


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
            if len(words) == len(tail) + 2 and words[1:-1] == tail and EVAL_PATH.match(words[-1]):
                return _unwrap(words[0])
        start = text.find("eval ", start + 1)
    return None


def _lex(text: str) -> Optional[List[Tok]]:
    tokens: List[Tok] = []
    chars: List[str] = []
    hidden: List[str] = []
    state = {"started": False, "expansion": 0}

    def flush() -> None:
        if state["started"]:
            tokens.append(Tok("".join(chars), "word", "".join(hidden), state["expansion"]))
        chars.clear()
        hidden.clear()
        state["started"] = False
        state["expansion"] = 0

    index = 0
    size = len(text)
    while index < size:
        char = text[index]
        if char in BLANKS:
            flush()
            index += 1
        elif char == "'":
            end = text.find("'", index + 1)
            if end == -1:
                return None
            state["started"] = True
            chars.append(text[index + 1:end])
            hidden.append("\0" * (end - index - 1))
            index = end + 1
        elif char == '"':
            piece = []
            index += 1
            while index < size and text[index] != '"':
                if text[index] == "\\" and index + 1 < size and text[index + 1] in '"\\$`':
                    index += 1
                piece.append(text[index])
                index += 1
            if index >= size:
                return None
            state["started"] = True
            chars.append("".join(piece))
            hidden.append("\0" * len(piece))
            index += 1
        elif char == "\\":
            if index + 1 >= size or text[index + 1] == "\n":
                return None
            state["started"] = True
            chars.append(text[index + 1])
            hidden.append("\0")
            index += 2
        elif char in OPERATOR_CHARS:
            flush()
            end = index
            while end < size and text[end] in OPERATOR_CHARS:
                end += 1
            tokens.append(Tok(text[index:end], "op", "", 0))
            index = end
        else:
            if not state["started"]:
                state["started"] = True
                following = text[index + 1] if index + 1 < size else " "
                if char == "#":
                    end = text.find("\n", index)
                    end = size if end == -1 else end
                    tokens.append(Tok(text[index:end], "comment", "", 0))
                    state["started"] = False
                    index = end
                    continue
                if char == "=":
                    state["expansion"] = 2
                elif char == "~":
                    plain = following in BLANKS + "/" or following in OPERATOR_CHARS
                    state["expansion"] = 1 if plain else 2
            chars.append(char)
            hidden.append(char)
            index += 1
    flush()
    return tokens


def _expand(tokens: Sequence[Tok], home: str) -> Optional[List[str]]:
    words = []
    for token in tokens:
        if token.kind != "word" or token.expansion == 2 or BRACES.search(token.unquoted):
            return None
        words.append(home + token.text[1:] if token.expansion == 1 else token.text)
    return words


def _plain_path(token: str) -> bool:
    return bool(token) and not token.startswith(("-", "~")) and not PATH_UNSAFE & set(token)


def _absolute(path: str, base: str) -> str:
    return os.path.normpath(os.path.join(base, path))


def target_roots(command: str, cwd: str) -> List[str]:
    tokens = _lex(command)
    candidates = [cwd]
    if tokens is not None:
        home = os.path.expanduser("~")
        if (len(tokens) > 2 and tokens[0].kind == "word" and tokens[0].text == "cd" and tokens[1].kind == "word"
                and tokens[2].kind == "op" and tokens[2].text in ("&&", ";")):
            path = _expand(tokens[1:2], home)
            if path:
                candidates.append(_absolute(path[0], cwd))
        for token in tokens:
            words = _expand([token], home)
            if words and words[0].startswith("/"):
                candidates.append(words[0])
    roots: List[str] = []
    seen = set()
    for path in candidates:
        directory = path if os.path.isdir(path) else os.path.dirname(path)
        if directory in seen:
            continue
        if len(seen) >= MAX_DIRECTORIES:
            break
        seen.add(directory)
        root = secret_guard.git_root(directory)
        if root is not None and root not in roots:
            roots.append(root)
            if len(roots) == MAX_ROOTS:
                break
    return roots


def _scan(args: Sequence[str], name: str, long_names: Sequence[str], short_letters: str) -> bool:
    value = VALUES.get(name, Value())
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg == "--":
            return False
        if arg.startswith("--"):
            option = arg[2:].split("=", 1)[0]
            if option and any(full.startswith(option) for full in long_names):
                return True
            if "=" not in arg and option in value.longs:
                index += 1
        elif arg.startswith("-") and len(arg) > 1:
            for position, letter in enumerate(arg[1:], 1):
                if letter in short_letters:
                    return True
                if letter in value.separate:
                    index += position == len(arg) - 1
                    break
                if letter in value.attached:
                    break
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


def _tracked_in(root: Optional[str], home: str, settings: Settings) -> Tuple[str, ...]:
    if root is None:
        return ()
    try:
        return tuple(secret_guard.tracked_protected(root, home, settings))
    except GuardError:
        return ()


def _worktree_files(target: str, workdir: str, home: str, settings: Settings) -> Tuple[str, ...]:
    path = _absolute(target, workdir)
    root = secret_guard.git_root(path)
    if root is None or root != os.path.realpath(path):
        return ()
    return _tracked_in(root, home, settings)


def _simple(command: str, home: str) -> Optional[Tuple[List[str], Optional[str], bool]]:
    command = command.strip(" \t")
    leading = LEADING.match(command)
    prefixed = bool(leading.group(2))
    command = (leading.group(1) or "") + command[leading.end():]
    if command.endswith(" 2>&1"):
        command = command[:-5]
    if not command or any(char in command for char in NOT_PLAIN):
        return None
    tokens = _lex(command)
    if not tokens:
        return None
    cd_path = None
    if tokens[0].kind == "word" and tokens[0].text == "cd":
        if len(tokens) < 4 or tokens[2].kind != "op" or tokens[2].text != "&&":
            return None
        path = _expand(tokens[1:2], home)
        if not path or not _plain_path(path[0]):
            return None
        cd_path = path[0]
        tokens = tokens[3:]
    words = _expand(tokens, home)
    if not words:
        return None
    return words, cd_path, prefixed


def grant(command: str, cwd: str, home: str, settings: Settings) -> Grant:
    home = home.rstrip("/")
    parsed = _simple(command, home)
    if parsed is None:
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
            name = " ".join(key)
            safe = True
            if tokens[0] == "git" and _scan(args, name, EXEC_LONG, EXEC_SHORT.get(key[1], "")):
                safe = False
            if key == ("gh", "auth", "status") and _scan(args, name, TOKEN_LONG, TOKEN_SHORT):
                safe = False
            if safe:
                if rule.npm:
                    opened += [home + "/.npmrc", "*/.npmrc"]
                if rule.remote:
                    opened.append(home + "/.ssh/*")
                if rule.gh:
                    opened.append(home + "/.config/gh/hosts.yml")
                if rule.tracked and not _scan(args, name, PREVIEW_LONG, PREVIEW_SHORT):
                    opened += _tracked_in(secret_guard.git_root(workdir), home, settings)
                if rule.target:
                    target = next((arg for arg in args if not arg.startswith("-")), None)
                    if target is not None:
                        opened += _worktree_files(target, workdir, home, settings)
                delete = rule.delete and not prefixed
    for words, opens in settings.exceptions:
        if tuple(tokens[:len(words)]) == words:
            opened += opens
    return Grant(tuple(dict.fromkeys(opened)), delete)
