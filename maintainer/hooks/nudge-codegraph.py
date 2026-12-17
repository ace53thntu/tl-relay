#!/usr/bin/env python3
# PreToolUse/Bash: points a grep for a code symbol at the CodeGraph index. Never blocks the command.
import json
import pathlib
import re
import shlex
import sys

SYMBOL = re.compile(r"[A-Za-z]*[a-z0-9][A-Z]\w+")
CODE = re.compile(r"\b(?:[cm]?[jt]sx?|py|go|java|kt|swift|rb|cs|cpp|cc|c|h|rs|php|scala|dart|vue|svelte)\b")
SKIP_DIRS = {"node_modules", "docs", "_knowledge"}
PREFIX = {"do", "then", "else", "{", "!", "time"}
ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.S)
VALUE_FLAGS = {"-A", "-B", "-C", "-m", "-f", "-t", "-T", "-j", "-M", "--type", "--type-not", "--exclude", "--exclude-dir"}
GLOB_FLAGS = {"-g", "--glob", "--include"}


def statements(command):
    lex = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
    words, piped = [], False
    for token in lex:
        if token.strip("();<>|&\n"):
            words.append(token)
            continue
        if "<<" in token:
            break
        if "<" in token or ">" in token:
            continue
        if not piped:
            yield words
        words, piped = [], token.strip("\n") == "|"
    if not piped:
        yield words


def search(words, cwd):
    """The pattern, paths and include globs of a grep, or None."""
    git = words[0] == "git"
    if git:
        words = words[1:]
        if words[:1] == ["-C"] and len(words) > 2:
            cwd, words = cwd / words[1], words[2:]
        if words[:1] != ["grep"]:
            return None
        recursive = True
    elif words[0] in ("grep", "egrep", "rg"):
        recursive = words[0] == "rg"
    else:
        return None
    pattern, rest, globs = None, [], []
    args = iter(words[1:])
    for arg in args:
        name, eq, value = arg.partition("=")
        if name in GLOB_FLAGS:
            globs.append(value if eq else next(args, ""))
        elif arg in ("-e", "--regexp"):
            pattern = next(args, "")
        elif arg in VALUE_FLAGS:
            next(args, None)
        elif arg.startswith("-") and arg != "-":
            recursive = recursive or arg == "--recursive" or bool(re.fullmatch(r"-\w*[rR]\w*", arg))
        else:
            rest.append(arg)
    if pattern is None:
        pattern, rest = (rest[0], rest[1:]) if rest else ("", [])
    paths = [cwd / p for p in rest or (["."] if recursive else [])]
    # An argument of git grep that is no path names a revision, and the index holds only the working tree.
    if git and not all(p.exists() for p in paths):
        return None
    return pattern, paths, globs


def symbol_in(pattern):
    """The first symbol, unless most alternatives are plain words."""
    parts = re.split(r"\\?\|", pattern)
    symbols = [m.group(0) for m in map(SYMBOL.search, parts) if m]
    return symbols[0] if symbols and 2 * len(symbols) >= len(parts) else None


def index_root(path):
    """The directory whose index covers path, or None."""
    if "$" in str(path):
        return None
    if path.suffix and not CODE.search(path.suffix) and not path.is_dir():
        return None
    for parent in (path, *path.parents):
        if (parent / ".codegraph").is_dir():
            inner = path.relative_to(parent).parts
            return None if any(p in SKIP_DIRS or p.startswith(".") for p in inner) else parent
    return None


def find(command, cwd):
    variables = {}
    for words in statements(command):
        words = [re.sub(r"\$\{?(\w+)\}?", lambda m: variables.get(m.group(1), m.group(0)), w) for w in words]
        while words:
            assign = ASSIGN.fullmatch(words[0])
            if assign:
                variables[assign.group(1)] = assign.group(2)
                words = words[1:]
            elif words[0] in PREFIX:
                words = words[1:]
            elif words[:2] == ["nice", "-n"]:
                words = words[3:]
            else:
                break
        found = search(words, cwd) if words else None
        if not found:
            continue
        pattern, paths, globs = found
        symbol = symbol_in(pattern)
        if not symbol or (globs and not any(CODE.search(g) for g in globs)):
            continue
        for path in paths:
            root = index_root(path)
            if root:
                return symbol, root
    return None


def main():
    payload = json.load(sys.stdin)
    hit = find(payload["tool_input"]["command"], pathlib.Path(payload["cwd"]))
    if not hit:
        return
    text = (
        'This command greps for "%s", and the CodeGraph index at %s covers that path. '
        "For a symbol, its callers or a call path, query codegraph_explore first, "
        'or run `codegraph explore "<names>"` in a shell. Grep is for what the index leaves out.' % hit
    )
    json.dump({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}, sys.stdout)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
