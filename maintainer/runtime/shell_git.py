"""Find the Git commands in a shell command and the folder of each."""
import os
import re
from typing import Dict, List, Mapping, NamedTuple, Optional, Tuple

PLACEHOLDER = "\ue000"
MKTEMP_PATH = "/nonexistent/tl-relay-mktemp"
GIT_ENV = ("GIT_DIR", "GIT_WORK_TREE")
SKIPPED = {"if", "then", "else", "elif", "while", "until", "do", "!", "{", "time", "builtin", "command"}
RUNNERS = {"env", "exec", "nice", "nohup", "sudo", "timeout", "xargs"}
ASSIGN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)(\+?=)(.*)\Z", re.DOTALL)
VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")
UNKNOWN = object()


class GitCall(NamedTuple):
    cwd: Optional[str]
    options: Tuple[str, ...]
    env: Dict[str, str]
    args: Tuple[str, ...]


class Word:
    __slots__ = ("text", "subs", "dropped")

    def __init__(self, text, subs, dropped=False):
        self.text = text
        self.subs = subs
        self.dropped = dropped


def unknown(text: str) -> bool:
    return "$" in text or "`" in text


def expand_home(text):
    return os.path.expanduser(text) if text == "~" or text.startswith("~/") else text


class ShellScanner:
    def __init__(self, text):
        self.text = text
        self.i = 0
        self.n = len(text)

    def scan(self):
        return self._scan(None)[0]

    def _heredoc_closes(self, after, delim, strip_tabs):
        nl = self.text.find("\n", after)
        if nl < 0:
            return False
        pos = nl + 1
        while pos <= self.n:
            end = self.text.find("\n", pos)
            line = self.text[pos:] if end < 0 else self.text[pos:end]
            if (line.lstrip("\t") if strip_tabs else line) == delim:
                return True
            if end < 0:
                return False
            pos = end + 1
        return False

    def _heredoc_word(self, j):
        text, n = self.text, self.n
        while j < n and text[j] in " \t":
            j += 1
        if j >= n or text[j] in "\n;|&()<>":
            return None
        chars = []
        while j < n and text[j] not in " \t\n;|&()<>":
            c = text[j]
            if c == "'":
                end = text.find("'", j + 1)
                if end < 0:
                    return None
                chars.append(text[j + 1:end])
                j = end + 1
            elif c == '"':
                j += 1
                buf = []
                while j < n and text[j] != '"':
                    if text[j] == "\\" and j + 1 < n:
                        buf.append(text[j + 1])
                        j += 2
                    else:
                        buf.append(text[j])
                        j += 1
                if j >= n:
                    return None
                chars.append("".join(buf))
                j += 1
            elif c == "\\":
                if j + 1 >= n:
                    return None
                chars.append(text[j + 1])
                j += 2
            else:
                chars.append(c)
                j += 1
        return "".join(chars), j

    def _skip_array(self, start):
        text, n = self.text, self.n
        depth, i, quote = 0, start, None
        while i < n:
            c = text[i]
            if quote:
                if c == "\\" and quote == '"' and i + 1 < n:
                    i += 2
                    continue
                if c == quote:
                    quote = None
                i += 1
                continue
            if c in "'\"":
                quote = c
                i += 1
                continue
            if c == "(":
                depth += 1
            elif c == ")":
                depth -= 1
                if depth == 0:
                    return i + 1
            i += 1
        raise ValueError("unbalanced bracket")

    def _substitution(self):
        text, i = self.text, self.i
        if text.startswith("$(", i) or text.startswith("<(", i) or text.startswith(">(", i):
            self.i += 2
            return self._scan(")")
        if text[i] == "`":
            self.i += 1
            return self._scan("`")
        return None

    def _scan(self, stop):
        text, n = self.text, self.n
        tokens, word_chars, subs = [], [], []
        word_started = drop_next_word = False
        pending, depth = [], 0

        def finish():
            nonlocal word_chars, subs, word_started, drop_next_word
            if not word_started:
                return
            if drop_next_word:
                drop_next_word = False
                if subs:
                    tokens.append(Word("".join(word_chars), subs, True))
            else:
                tokens.append(Word("".join(word_chars), subs))
            word_chars, subs, word_started = [], [], False

        def redirection():
            nonlocal word_chars, subs, word_started, drop_next_word
            if word_started:
                if not subs and word_chars and "".join(word_chars).isdigit():
                    word_chars, subs, word_started = [], [], False
                else:
                    finish()
            drop_next_word = True

        while self.i < n:
            c = text[self.i]
            if stop == "`" and c == "`":
                finish()
                self.i += 1
                return tokens, self.i
            if stop == ")" and c == ")" and depth == 0:
                finish()
                self.i += 1
                return tokens, self.i
            if c == "\\":
                if self.i + 1 < n:
                    nxt = text[self.i + 1]
                    if nxt != "\n":
                        word_chars.append(nxt)
                        word_started = True
                    self.i += 2
                else:
                    self.i += 1
                continue
            if c == "'":
                j = text.find("'", self.i + 1)
                if j < 0:
                    raise ValueError("unbalanced quotes")
                word_chars.append(text[self.i + 1:j])
                word_started = True
                self.i = j + 1
                continue
            if c == '"':
                word_started = True
                self.i += 1
                while True:
                    if self.i >= n:
                        raise ValueError("unbalanced quotes")
                    ch = text[self.i]
                    if ch == '"':
                        self.i += 1
                        break
                    if ch == "\\":
                        if self.i + 1 >= n:
                            raise ValueError("unbalanced quotes")
                        nxt = text[self.i + 1]
                        if nxt == "\n":
                            self.i += 2
                        elif nxt in '$`"\\':
                            word_chars.append(nxt)
                            self.i += 2
                        else:
                            word_chars.append("\\")
                            self.i += 1
                        continue
                    sub = self._substitution()
                    if sub is not None:
                        word_chars.append(PLACEHOLDER)
                        subs.append(sub[0])
                        continue
                    word_chars.append(ch)
                    self.i += 1
                continue
            if c == "#" and not word_started:
                nl = text.find("\n", self.i)
                self.i = n if nl < 0 else nl
                continue
            sub = self._substitution()
            if sub is not None:
                word_chars.append(PLACEHOLDER)
                subs.append(sub[0])
                word_started = True
                continue
            if c == "<" and text.startswith("<<", self.i) and not text.startswith("<<<", self.i):
                j = self.i + 2
                strip_tabs = j < n and text[j] == "-"
                if strip_tabs:
                    j += 1
                parsed = self._heredoc_word(j)
                if parsed is not None and self._heredoc_closes(parsed[1], parsed[0], strip_tabs):
                    redirection()
                    drop_next_word = False
                    pending.append((parsed[0], strip_tabs))
                    self.i = parsed[1]
                    continue
                word_started = True
                word_chars.append("<<-" if strip_tabs else "<<")
                self.i += 3 if strip_tabs else 2
                continue
            if c == "<" or c == ">":
                redirection()
                j = self.i + 1
                if c == "<" and text.startswith("<<<", self.i):
                    j = self.i + 3
                elif j < n and text[j] in "<>|&":
                    j += 1
                self.i = j
                continue
            if c == "&" and self.i + 1 < n and text[self.i + 1] == ">":
                redirection()
                j = self.i + 2
                self.i = j + 1 if j < n and text[j] == ">" else j
                continue
            if c == "(":
                if word_started and not subs and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=\Z", "".join(word_chars)):
                    word_chars.append(PLACEHOLDER)
                    self.i = self._skip_array(self.i)
                    continue
                finish()
                tokens.append("(")
                if stop == ")":
                    depth += 1
                self.i += 1
                continue
            if c == ")":
                finish()
                tokens.append(")")
                if stop == ")" and depth > 0:
                    depth -= 1
                self.i += 1
                continue
            if c in " \t":
                finish()
                self.i += 1
                continue
            if c == "\n":
                finish()
                tokens.append("\n")
                self.i += 1
                for delim, strip_tabs in pending:
                    while self.i < n:
                        end = text.find("\n", self.i)
                        line = text[self.i:] if end < 0 else text[self.i:end]
                        self.i = n if end < 0 else end + 1
                        if (line.lstrip("\t") if strip_tabs else line) == delim or end < 0:
                            break
                pending = []
                continue
            if c in ";&|":
                finish()
                tokens.append(c)
                j = self.i + 1
                while j < n and text[j] == c:
                    j += 1
                self.i = j
                continue
            word_chars.append(c)
            word_started = True
            self.i += 1
        if stop is not None:
            raise ValueError("unbalanced quotes")
        finish()
        return tokens, self.i


class _Reader:
    def __init__(self, cwd, environ, named=None):
        self.cwd = cwd
        self.variables = {}
        self.exported = {}
        self.environ = environ
        self.calls = []
        self.named = named
        self.allow_source = True

    def snapshot(self):
        return self.cwd, dict(self.variables), dict(self.exported)

    def restore(self, snap):
        self.cwd, self.variables, self.exported = snap[0], dict(snap[1]), dict(snap[2])

    def expand_vars(self, text):
        def repl(m):
            name = m.group(1) or m.group(2)
            if name == "PWD":
                return self.cwd if self.cwd is not None else m.group(0)
            if name == "OLDPWD":
                return m.group(0)
            if name in self.variables:
                value = self.variables[name]
                return m.group(0) if value is UNKNOWN else value
            if name in self.environ and self.environ[name] is not None:
                return self.environ[name]
            return m.group(0)
        return VAR_RE.sub(repl, text)

    def single_mktemp(self, tokens):
        if not tokens or not all(isinstance(t, Word) for t in tokens):
            return False
        first = tokens[0]
        return not first.subs and first.text.rsplit("/", 1)[-1] == "mktemp"

    def resolve(self, word):
        text = word.text
        for inner in word.subs:
            snap = self.snapshot()
            fresh = self.single_mktemp(inner)
            self.run_tokens(inner, self.allow_source)
            self.restore(snap)
            text = text.replace(PLACEHOLDER, MKTEMP_PATH if fresh else PLACEHOLDER, 1)
        resolved = self.expand_vars(text).replace(PLACEHOLDER, "$")
        if self.named is not None and not word.dropped:
            value = resolved
            match = ASSIGN_RE.match(word.text)
            if match:
                value = resolved[len(match.group(1)) + len(match.group(2)):]
            elif word.text.startswith("-") and "=" in word.text:
                value = resolved.split("=", 1)[1]
            self.named.append((self.cwd, expand_home(value)))
        return resolved

    def resolve_all(self, words):
        resolved = []
        for word in words:
            text = self.resolve(word)
            if not word.dropped:
                resolved.append(text)
        return resolved

    def assignment_value(self, match, resolved):
        return expand_home(resolved[len(match.group(1)) + len(match.group(2)):])

    def assign(self, match, resolved, export=False):
        name, op = match.group(1), match.group(2)
        if op == "+=":
            self.variables[name] = UNKNOWN
            if export or name in self.exported:
                self.exported[name] = UNKNOWN
            return
        value = self.assignment_value(match, resolved)
        self.variables[name] = value
        if export or name in self.exported:
            self.exported[name] = value

    def change_folder(self, target):
        if target is None:
            self.cwd = os.path.expanduser("~")
        elif target == "-" or unknown(target):
            self.cwd = None
        else:
            target = expand_home(target)
            if os.path.isabs(target):
                self.cwd = os.path.normpath(target)
            elif self.cwd is not None:
                self.cwd = os.path.normpath(os.path.join(self.cwd, target))

    def source(self, path):
        path = expand_home(path)
        if unknown(path):
            return
        if not os.path.isabs(path):
            if self.cwd is None:
                return
            path = os.path.join(self.cwd, path)
        if not path.endswith(".sh") or not os.path.isfile(path):
            return
        try:
            if os.path.getsize(path) > 65536:
                return
            with open(path, "rb") as handle:
                data = handle.read(65537)
            if len(data) > 65536:
                return
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            return
        old, self.allow_source = self.allow_source, False
        try:
            self.run_tokens(ShellScanner(text).scan(), False)
        finally:
            self.allow_source = old

    def run_tokens(self, tokens, allow_source=True):
        stack, words = [], []
        for tok in tokens:
            if isinstance(tok, Word):
                words.append(tok)
                continue
            self.run_command(words, allow_source)
            words = []
            if tok == "(":
                stack.append(self.snapshot())
            elif tok == ")" and stack:
                self.restore(stack.pop())
        self.run_command(words, allow_source)

    def run_command(self, words, allow_source=True):
        if not words:
            return
        idx = 0
        while idx < len(words) and (words[idx].dropped or words[idx].text in SKIPPED or ASSIGN_RE.match(words[idx].text)):
            idx += 1
        if idx == len(words):
            for word in words:
                resolved = self.resolve(word)
                match = ASSIGN_RE.match(word.text)
                if match and not word.dropped:
                    self.assign(match, resolved)
            return
        prefix_env = {}
        for word in words[:idx]:
            resolved = self.resolve(word)
            if word.dropped:
                continue
            match = ASSIGN_RE.match(word.text)
            if match and match.group(1) in GIT_ENV:
                prefix_env[match.group(1)] = UNKNOWN if match.group(2) == "+=" else self.assignment_value(match, resolved)
        cmd = self.resolve(words[idx])
        rest = words[idx + 1:]
        if is_lone_variable(words[idx].text):
            parts = cmd.split()
            if len(parts) > 1:
                cmd = parts[0]
                rest = [Word(part, []) for part in parts[1:]] + rest
        base = cmd.rsplit("/", 1)[-1]
        if base == "git":
            pairs = []
            for word in rest:
                text = self.resolve(word)
                if not word.dropped:
                    pairs.append((word.text, text))
            if pairs and is_lone_variable(pairs[0][0]) and pairs[0][1].startswith("-"):
                parts = pairs[0][1].split()
                pairs = [(part, part) for part in parts] + pairs[1:]
            self.handle_git([text for _, text in pairs], prefix_env)
        elif cmd in ("export", "declare", "local", "readonly", "typeset"):
            for word in rest:
                resolved = self.resolve(word)
                if word.dropped:
                    continue
                match = ASSIGN_RE.match(word.text)
                if match:
                    self.assign(match, resolved, export=(cmd == "export"))
                elif cmd == "export" and resolved in self.variables and self.variables[resolved] is not UNKNOWN:
                    self.exported[resolved] = self.variables[resolved]
        elif cmd in ("cd", "pushd"):
            target = None
            for arg in self.resolve_all(rest):
                if len(arg) <= 1 or not arg.startswith("-"):
                    target = arg
                    break
            self.change_folder(target)
        elif cmd == "popd":
            self.resolve_all(rest)
            self.cwd = None
        elif cmd == "for":
            args = self.resolve_all(rest)
            if args and IDENT_RE.match(args[0]):
                self.variables[args[0]] = UNKNOWN
                if args[0] in self.exported:
                    self.exported[args[0]] = UNKNOWN
        elif cmd == "read":
            skip = False
            for arg in self.resolve_all(rest):
                if skip:
                    skip = False
                elif len(arg) > 1 and arg.startswith("-"):
                    skip = arg in ("-d", "-n", "-N", "-p", "-t", "-u", "-a", "-i")
                elif IDENT_RE.match(arg):
                    self.variables[arg] = UNKNOWN
                    if arg in self.exported:
                        self.exported[arg] = UNKNOWN
        elif cmd == "unset":
            for arg in self.resolve_all(rest):
                if not (len(arg) > 1 and arg.startswith("-")) and IDENT_RE.match(arg):
                    self.variables[arg] = UNKNOWN
                    self.exported.pop(arg, None)
        elif cmd in (".", "source"):
            args = self.resolve_all(rest)
            if allow_source and args:
                target = next((arg for arg in args if len(arg) <= 1 or not arg.startswith("-")), None)
                if target is not None:
                    self.source(target)
        elif cmd in RUNNERS:
            resolved = []
            for word in rest:
                text = self.resolve(word)
                if not word.dropped:
                    resolved.append((word, text))
            git_at = next((i for i, (raw, text) in enumerate(resolved)
                           if not ASSIGN_RE.match(raw.text) and text.rsplit("/", 1)[-1] == "git"), None)
            if git_at is None:
                return
            for raw, text in resolved[:git_at]:
                match = ASSIGN_RE.match(raw.text)
                if match and match.group(1) in GIT_ENV:
                    prefix_env[match.group(1)] = UNKNOWN if match.group(2) == "+=" else self.assignment_value(match, text)
            args = [(raw.text, text) for raw, text in resolved[git_at + 1:]]
            if args and is_lone_variable(args[0][0]) and args[0][1].startswith("-"):
                parts = args[0][1].split()
                args = [(part, part) for part in parts] + args[1:]
            args = [text for _, text in args]
            xargs = base == "xargs" or any(text.rsplit("/", 1)[-1] == "xargs" for _, text in resolved[:git_at])
            mark = None
            if xargs:
                before = [text for _, text in resolved[:git_at]]
                for i, text in enumerate(before):
                    if text.startswith("-I"):
                        mark = text[2:] if len(text) > 2 else before[i + 1] if i + 1 < len(before) else None
                        if mark:
                            break
                if mark:
                    args = [text.replace(mark, "$") for text in args]
                args.append("$")
            self.handle_git(args, prefix_env)
        else:
            self.resolve_all(rest)

    def handle_git(self, words, prefix_env):
        options, first_folder, i = [], None, 0
        while i < len(words):
            w = words[i]
            if w in ("-C", "--git-dir", "--work-tree", "-c", "--namespace", "--config-env"):
                if i + 1 < len(words):
                    value = words[i + 1]
                    if w in ("-C", "--git-dir", "--work-tree"):
                        value = expand_home(value)
                        options.extend((w, value))
                        first_folder = first_folder or (w, value)
                    i += 2
                else:
                    i += 1
                continue
            if w.startswith("--git-dir=") or w.startswith("--work-tree="):
                name, value = w.split("=", 1)
                value = expand_home(value)
                options.append(name + "=" + value)
                first_folder = first_folder or (name, value)
                i += 1
                continue
            if w.startswith("--namespace=") or w.startswith("--config-env="):
                i += 1
                continue
            if w.startswith("-") and w != "-":
                i += 1
                continue
            break
        cwd = self.cwd
        if cwd is None and first_folder is not None and first_folder[0] == "-C" and os.path.isabs(first_folder[1]):
            cwd = "/"
        env = {k: v for k, v in self.exported.items() if k in GIT_ENV and v is not UNKNOWN}
        env.update((k, v) for k, v in prefix_env.items() if k in GIT_ENV and v is not UNKNOWN)
        self.calls.append(GitCall(cwd, tuple(options), env, tuple(words[i:])))


def is_lone_variable(text):
    return VAR_RE.fullmatch(text) is not None


def git_calls(command: str, cwd: str, environ: Mapping[str, str]) -> List[GitCall]:
    reader = _Reader(cwd, environ)
    reader.run_tokens(ShellScanner(command).scan(), True)
    return reader.calls


def named_paths(command: str, cwd: str, environ: Mapping[str, str]) -> List[Tuple[Optional[str], str]]:
    reader = _Reader(cwd, environ, named=[])
    reader.run_tokens(ShellScanner(command).scan(), True)
    return reader.named
