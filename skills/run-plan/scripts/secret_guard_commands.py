import os, re, shlex, string, sys
from typing import Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import secret_guard
from secret_guard import GuardError, Settings

WRAP_PREFIX = ("trap '__cc_rc=$?; [ \"$__cc_rc\" -eq 0 ] || printf \"\\n[exit code %s]\\n\" \"$__cc_rc\"; "
               "exit 0' EXIT\n")
BASH_CHECK = re.compile(r"""\A\{ case "\$\{BASH_VERSINFO-\}" in '[0-9]'(?:\|'[0-9]')*\) \\builtin printf '%s\\n' """
                        r"""'__CLAUDE_CODE_DID_NOT_RUN_BASH_TOO_OLD='"\$\{BASH_VERSION-\}" >&2; """
                        r"""\\builtin exit 126; \\exit 126;; esac; \} && (?=source )""")
EVAL_TAILS = (["<", "/dev/null", "&&", "pwd", "-P", ">|"], ["&&", "pwd", "-P", ">|"])
EVAL_PATH = re.compile(r"\A/[A-Za-z0-9._/+@=, -]+\Z")
LEADING = re.compile(r"\A(cd [^\s;&|<>()$`\\'\"]+ && )?(GH_TOKEN=\$\(gh auth token -u [A-Za-z0-9][A-Za-z0-9-]*\) )?")
OPERATOR_CHARS = "();<>|&"
BLANKS = " \t\n"
NOT_PLAIN = "\r`$\\"
LITERAL_IN_SINGLE_QUOTES = "$\\"
QUOTED = re.compile(r""""[^"]*"|'[^']*'""")
BRACES = re.compile(r"\{(?=.*(?:,|\.\.))", re.DOTALL)
GLOB = re.compile(r"[*?\[]")
MULTIPLE = re.compile(BRACES.pattern + "|" + GLOB.pattern, re.DOTALL)
ASSIGNED_PATH = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*=(/[^$`]*)\Z", re.DOTALL)
ASSIGNED_TILDE = re.compile(r"\A[A-Za-z_][A-Za-z0-9_]*\+?=(?:.*:)?~", re.DOTALL)
CONTINUATION = "\\\n"
MAX_PATH = 4096
PATH_UNSAFE = frozenset("*?[]{}!")
MAX_ROOTS = 5
MAX_DIRECTORIES = 25
ALLOWED_GIT_CONFIG = ("user.name=", "user.email=")
ALLOWED_GIT_HELPERS = ("credential.helper=", "credential.helper=!gh auth git-credential")
DIRECTORY_FLAGS = ("-C", "--dir", "--prefix")
PATH_OPTIONS = {"git": ("-C",), "pnpm": ("-C", "--dir", "--prefix"), "yarn": ("-C",), "npm": ("--dir", "--prefix")}
PREVIEW_LONG = ("patch", "verbose", "interactive", "edit")
PREVIEW_SHORT = "pvie"
EXEC_LONG = ("exec", "upload-pack", "receive-pack", "config")
EXEC_LONG_ONLY = {"clone": ("template",)}
EXEC_SHORT = {"clone": "cu", "ls-remote": "u", "rebase": "x"}
TOKEN_LONG = ("show-token",)
TOKEN_SHORT = "t"
EXACT_FLAGS = ("force", "recurse-submodules")


class Value(NamedTuple):
    separate: str = ""
    attached: str = ""
    longs: Tuple[str, ...] = ()


DIFF_VALUES = ("unified", "inter-hunk-context")
FETCH_VALUES = ("upload-pack", "depth", "deepen", "shallow-since", "shallow-exclude", "refmap", "server-option",
                "negotiation-tip")
VALUES: Dict[str, Value] = {
    "git add": Value("U", "", ("chmod", "pathspec-from-file") + DIFF_VALUES),
    "git commit": Value("mFCctU", "Su", ("message", "file", "reuse-message", "reedit-message", "fixup", "squash",
                                          "author", "date", "template", "cleanup", "trailer",
                                          "pathspec-from-file") + DIFF_VALUES),
    "git merge": Value("mFsX", "S", ("message", "file", "strategy", "strategy-option", "into-name", "cleanup")),
    "git rebase": Value("sXxC", "Sr", ("strategy", "strategy-option", "onto", "exec", "trailer", "whitespace",
                                        "empty")),
    "git pull": Value("sXo", "Srj", ("strategy", "strategy-option", "cleanup") + FETCH_VALUES),
    "git push": Value("o", "", ("push-option", "repo", "recurse-submodules", "receive-pack", "exec")),
    "git fetch": Value("jo", "", ("jobs", "filter", "submodule-prefix", "recurse-submodules-default") + FETCH_VALUES),
    "git ls-remote": Value("o", "", ("upload-pack", "exec", "sort", "server-option")),
    "git clone": Value("bojuc", "", ("branch", "origin", "depth", "jobs", "template", "reference",
                                      "reference-if-able", "revision", "upload-pack", "shallow-since",
                                      "shallow-exclude", "separate-git-dir", "ref-format", "config",
                                      "server-option", "filter", "bundle-uri")),
    "git switch": Value("cC", "t", ("create", "force-create", "conflict", "orphan")),
    "git checkout": Value("bBU", "t", ("conflict", "orphan", "pathspec-from-file") + DIFF_VALUES),
    "git stash": Value("mU", "", ("message", "pathspec-from-file", "to-ref") + DIFF_VALUES),
    "git worktree add": Value("bB", "", ("reason",)),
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
FILE_HOOK = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..",
                                          "maintainer", "hooks", "secret-guard-files.py"))
FILE_HOOK_GRANT = Grant(("*/.npmrc",), False)
GH_COMMANDS = ("agent-task", "api", "attestation", "browse", "cache", "discussion", "event", "gist",
               "gpg-key", "issue", "label", "licenses", "org", "pr", "preview", "project", "release", "repo",
               "ruleset", "run", "search", "secret", "ssh-key", "status", "variable", "workflow")
GH_FILE_SUBCOMMANDS = ("create", "new", "upload")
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
    return command[len(WRAP_PREFIX):] if command.startswith(WRAP_PREFIX) else command


def skip_bash_check(text: str) -> str:
    return BASH_CHECK.sub("", text)


def extract_command(text: str) -> Optional[str]:
    text = skip_bash_check(text)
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


def _skip_continuations(text: str, index: int) -> int:
    while text.startswith(CONTINUATION, index):
        index += len(CONTINUATION)
    return index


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
        if text.startswith(CONTINUATION, index):
            index = _skip_continuations(text, index)
        elif char in BLANKS:
            flush()
            if char == "\n" and tokens:
                tokens.append(Tok(char, "op", "", 0))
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
                if text.startswith(CONTINUATION, index):
                    index = _skip_continuations(text, index)
                    continue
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
            if index + 1 >= size:
                return None
            state["started"] = True
            chars.append(text[index + 1])
            hidden.append("\0")
            index += 2
        elif char in OPERATOR_CHARS:
            flush()
            operator = ""
            while index < size and text[index] in OPERATOR_CHARS:
                operator += text[index]
                index = _skip_continuations(text, index + 1)
            tokens.append(Tok(operator, "op", "", 0))
        else:
            if not state["started"]:
                state["started"] = True
                after = _skip_continuations(text, index + 1)
                following = text[after] if after < size else " "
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
            elif char in "~=" and not any(chars):
                state["expansion"] = 2
            chars.append(char)
            hidden.append(char)
            index += 1
    flush()
    return tokens


def _at_home(token: Tok, home: str) -> Tok:
    if token.expansion != 1:
        return token
    return token._replace(text=home + token.text[1:], unquoted="\0" * len(home) + token.unquoted[1:])


def _stray_brace(text: str) -> bool:
    depth = 0
    for char in text:
        depth += (char == "{") - (char == "}")
        if depth < 0:
            return True
    return False


def _expand(tokens: Sequence[Tok], home: str) -> Optional[List[Tok]]:
    words = []
    for token in tokens:
        if token.kind != "word" or token.expansion == 2 or BRACES.search(token.unquoted):
            return None
        if ASSIGNED_TILDE.match(token.unquoted):
            return None
        if _stray_brace(token.unquoted) or token.text.startswith("-") and GLOB.search(token.unquoted):
            return None
        words.append(_at_home(token, home))
    return words


def _leading_path(token: Tok, home: str) -> str:
    if token.kind != "word" or token.expansion == 2:
        return ""
    word = _at_home(token, home)
    multiple = MULTIPLE.search(word.unquoted)
    return word.text[:multiple.start()] if multiple else word.text


def _plain_path(token: str) -> bool:
    return bool(token) and not token.startswith(("-", "~")) and not PATH_UNSAFE & set(token)


def _absolute(path: str, base: str) -> str:
    return os.path.normpath(os.path.join(base, path))


def target_roots(command: str, cwd: str) -> List[str]:
    tokens = _lex(command)
    candidates = [cwd]
    if tokens is not None:
        home = os.path.expanduser("~")
        base = cwd
        if (len(tokens) > 2 and tokens[0].kind == "word" and tokens[0].text == "cd" and tokens[1].kind == "word"
                and tokens[2].kind == "op" and tokens[2].text in ("&&", ";")):
            path = _leading_path(tokens[1], home)
            if path:
                base = _absolute(path, cwd)
                candidates.append(base)
        values = [_leading_path(value, home) for flag, value in zip(tokens, tokens[1:]) if flag.text in DIRECTORY_FLAGS]
        candidates += [_absolute(value, base) for value in values if value]
        candidates += [path for path in (_leading_path(token, home) for token in tokens) if path.startswith("/")]
        assigned = (ASSIGNED_PATH.match(token.text) for token in tokens if token.kind == "word")
        candidates += [match.group(1) for match in assigned if match]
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


def _scan(args: Sequence[Tok], name: str, long_names: Sequence[str], short_letters: str) -> bool:
    value = VALUES.get(name, Value())
    is_value = False
    for token in args:
        arg = token.text
        if GLOB.match(token.unquoted):
            return True
        if is_value:
            is_value = False
        elif arg == "--":
            return False
        elif arg.startswith("--"):
            option, equals, _ = arg[2:].partition("=")
            if any(full.startswith(option) for full in long_names):
                return True
            if not equals:
                is_value = option in value.longs
                if not is_value and option not in EXACT_FLAGS and any(full.startswith(option) for full in value.longs):
                    return True
        elif arg.startswith("-"):
            for position, letter in enumerate(arg[1:], 1):
                if letter in short_letters:
                    return True
                if letter in value.separate:
                    is_value = position == len(arg) - 1
                    break
                if letter in value.attached:
                    break
    return False


def _previews(args: Sequence[Tok], name: str) -> bool:
    if name == "git stash" and args and (args[0].text in ("show", "list") or GLOB.search(args[0].unquoted)):
        return any(arg.text.startswith("-") or GLOB.search(arg.unquoted) for arg in args)
    return _scan(args, name, PREVIEW_LONG, PREVIEW_SHORT)


def _lowered_spellings(path: str) -> List[str]:
    return [spelling.casefold() for spelling in secret_guard.spellings(path)]


def _path_parts(token: Tok) -> Iterator[Tuple[str, str]]:
    text = token.text
    starts = {0} | {index + 1 for index, char in enumerate(text) if char in '=@:,"'}
    if text.startswith("-"):
        letters = len(text) - len(text[1:].lstrip(string.ascii_letters))
        starts.update(range(2, letters + 1))
    glob = GLOB.search(token.unquoted)
    rest = text[glob.start():] if glob else ""
    for start in sorted(starts):
        if glob and glob.start() < start:
            glob = GLOB.search(token.unquoted, start)
            rest = text[glob.start():] if glob else ""
        if glob:
            yield text[start:min(glob.start(), start + MAX_PATH + 1)], rest
            continue
        whole = text[start:start + MAX_PATH + 1]
        if len(whole) <= MAX_PATH:
            yield whole, ""
        pieces = {re.split('[#,"]', whole, maxsplit=1)[0]}
        if start in (0, text.find("=") + 1):
            pieces.update(whole[:index] for index, char in enumerate(whole) if char == "#")
        for piece in pieces - {whole}:
            yield piece, ""


def _below_alias_root(path: str) -> bool:
    return ("/" + path.lstrip("/")).startswith(secret_guard.ALIAS_ROOTS)


def _names_home_path(args: Sequence[Tok], bases: Sequence[str], home: str, opened: Sequence[str]) -> bool:
    files = [entry
             for path in opened if path.startswith(home + "/")
             for spelling in _lowered_spellings(path.rstrip("*"))
             for entry in ((spelling, spelling + "/") if path.endswith("/*") else (spelling,))]
    if not files:
        return False
    files += secret_guard.ALIAS_ROOTS
    for token in args:
        for path, rest in _path_parts(token):
            if ".." in rest:
                return True
            if not path and not rest or len(path) > MAX_PATH:
                continue
            named = [os.path.join(base, path) for base in bases]
            if path.startswith("~/"):
                named.append(home + path[1:])
            for full in named:
                if _below_alias_root(full):
                    return True
                if rest:
                    directory, name = os.path.split(full)
                    head = os.path.join(secret_guard.real_path(directory), name).casefold()
                    if any(item.startswith(head) or item.endswith("/") and head.startswith(item) for item in files):
                        return True
                elif any(found == item or item.endswith("/") and found.startswith(item)
                         for found in _lowered_spellings(full) for item in files):
                    return True
    return False


def _gh_expands(key: Tuple[str, ...], args: Sequence[Tok]) -> bool:
    if key[0] != "gh":
        return False
    if any(GLOB.search(arg.unquoted) for arg in args):
        return True
    return (key[1] in ("gist", "release") and any(arg.text in GH_FILE_SUBCOMMANDS for arg in args)
            and any("\\" in arg.text or GLOB.search(arg.text) for arg in args))


def _gh_forwards_exec(key: Tuple[str, ...], args: Sequence[Tok]) -> bool:
    texts = [arg.text for arg in args]
    if key not in (("gh", "gist"), ("gh", "repo")) or "--" not in texts:
        return False
    return any(_scan([arg], "git clone", EXEC_LONG + EXEC_LONG_ONLY["clone"], EXEC_SHORT["clone"])
               for arg in args[texts.index("--"):])


def _moves(path: str, base: str) -> bool:
    full = os.path.join(base, path)
    plain = os.path.normpath(full)
    return (_below_alias_root(full) or _below_alias_root(plain)
            or secret_guard.real_path(full) != secret_guard.real_path(plain))


def _shell_folder(cwd: str) -> str:
    logical = os.environ.get("PWD", cwd)
    try:
        return logical if os.path.samefile(logical, cwd) else cwd
    except OSError:
        return cwd


def _git_prefix(tokens: List[str], base: str) -> Optional[Tuple[List[str], str]]:
    workdir = base
    index = 1
    while index < len(tokens) and tokens[index].startswith("-"):
        option = tokens[index]
        if index + 1 >= len(tokens):
            return None
        value = tokens[index + 1]
        if option == "-C" and _plain_path(value) and not _moves(value, workdir):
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
        if (tokens[index] not in paths or index + 1 >= len(tokens) or not _plain_path(tokens[index + 1])
                or _moves(tokens[index + 1], workdir)):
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
        paths = secret_guard.tracked_protected(root, home, settings)
        kept = [path for path in paths if secret_guard.real_path(path) == path and "*" not in path]
        return tuple(secret_guard.content_known(root, kept))
    except GuardError:
        return ()


def _worktree_files(target: str, workdir: str, home: str, settings: Settings) -> Tuple[str, ...]:
    path = _absolute(target, workdir)
    root = secret_guard.git_root(path)
    if root is None or root != secret_guard.real_path(path):
        return ()
    return _tracked_in(root, home, settings)


def _without_literals(command: str) -> str:
    drop = str.maketrans("", "", LITERAL_IN_SINGLE_QUOTES)
    return QUOTED.sub(lambda match: match[0].translate(drop) if match[0][0] == "'" else match[0], command)


def _simple(command: str, home: str) -> Optional[Tuple[List[Tok], Optional[str], bool]]:
    command = command.strip(BLANKS)
    leading = LEADING.match(command)
    prefixed = bool(leading.group(2))
    command = (leading.group(1) or "") + command[leading.end():]
    if command.endswith(" 2>&1"):
        command = command[:-5]
    if not command or any(char in _without_literals(command) for char in NOT_PLAIN):
        return None
    tokens = _lex(command)
    if not tokens:
        return None
    cd_path = None
    if tokens[0].kind == "word" and tokens[0].text == "cd":
        if len(tokens) < 4 or tokens[2].kind != "op" or tokens[2].text != "&&":
            return None
        path = _expand(tokens[1:2], home)
        if not path or not _plain_path(path[0].text) or path[0].text.startswith("+"):
            return None
        cd_path = path[0].text
        tokens = tokens[3:]
    words = _expand(tokens, home)
    if not words or words[0].text != "gh" and any(char in command for char in LITERAL_IN_SINGLE_QUOTES):
        return None
    return words, cd_path, prefixed


def is_file_hook(command: str) -> bool:
    if any(char in command for char in NOT_PLAIN + "\n"):
        return False
    tokens = _lex(command)
    if tokens is None or len(tokens) != 4 or any(token.kind != "word" or token.expansion for token in tokens):
        return False
    assigned, program, isolated, script = tokens
    return (assigned.text.startswith("TL_RELAY_HOME=") and program.text == "/usr/bin/python3" and isolated.text == "-I"
            and os.path.realpath(script.text) == FILE_HOOK)


def grant(command: str, cwd: str, home: str, settings: Settings) -> Grant:
    if is_file_hook(command.strip(BLANKS)):
        return FILE_HOOK_GRANT
    home = home.rstrip("/")
    parsed = _simple(command, home)
    if parsed is None:
        return EMPTY
    words, cd_path, prefixed = parsed
    tokens = [word.text for word in words]
    base = _absolute(cd_path, cwd) if cd_path else cwd
    moved = cd_path and any(_moves(cd_path, folder) for folder in (cwd, _shell_folder(cwd)))
    split = None if moved else _tool_prefix(tokens, base)
    opened: List[str] = []
    delete = False
    if split is not None:
        rest, workdir = split
        found = _lookup(tokens[0], rest)
        if found is not None:
            key, rule = found
            args = words[len(words) - len(rest) + len(key) - 1:]
            name = " ".join(key)
            home_paths: List[str] = []
            if rule.npm:
                home_paths += [home + "/.npmrc", "*/.npmrc"]
            if rule.remote:
                home_paths.append(home + "/.ssh/*")
            if rule.gh:
                home_paths.append(home + "/.config/gh/hosts.yml")
            top = secret_guard.git_root(workdir) if key[0] == "git" else None
            bases = [base, workdir, top or workdir]
            safe = not _names_home_path(args, bases, home, home_paths) and not _gh_expands(key, args)
            if _gh_forwards_exec(key, args):
                safe = False
            if key[0] == "git" and any(name in os.environ for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR")):
                safe = False
            if tokens[0] == "git" and not rule.delete and _scan(
                    args, name, EXEC_LONG + EXEC_LONG_ONLY.get(key[1], ()), EXEC_SHORT.get(key[1], "")):
                safe = False
            if key == ("gh", "auth", "status") and _scan(args, name, TOKEN_LONG, TOKEN_SHORT):
                safe = False
            if safe:
                opened += home_paths
                if rule.tracked and not _previews(args, name):
                    opened += _tracked_in(secret_guard.git_root(workdir), home, settings)
                if rule.target:
                    target = next((arg.text for arg in args if not arg.text.startswith("-")), None)
                    if target is not None:
                        opened += _worktree_files(target, workdir, home, settings)
                delete = rule.delete and not prefixed
    for row, opens in settings.exceptions:
        if tuple(tokens[:len(row)]) == row:
            opened += opens
    return Grant(tuple(dict.fromkeys(opened)), delete)
