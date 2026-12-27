"""Decide whether a Git command can lose uncommitted work."""
from typing import Callable, Optional, Sequence

STASH_DELETIONS = frozenset(("git stash pop", "git stash drop", "git stash clear", "git stash branch"))


def _scan(args, short_values=(), long_values=()):
    short = set()
    long = []
    words = []
    trailing = []
    after_dashdash = False
    i = 0
    while i < len(args):
        token = args[i]
        if after_dashdash:
            trailing.append(token)
        elif token == "--":
            after_dashdash = True
        elif token.startswith("--"):
            long.append(token)
            if "=" not in token and token in long_values:
                i += 1
        elif token.startswith("-") and token != "-":
            letters = token[1:]
            for position, letter in enumerate(letters):
                short.add(letter)
                if letter in short_values:
                    if position == len(letters) - 1:
                        i += 1
                    break
        else:
            words.append(token)
        i += 1
    return short, long, words, trailing


def loses_work(args: Sequence[str], is_path: Callable[[str], bool]) -> Optional[str]:
    if not args:
        return None
    command = args[0]
    if command == "stash":
        rest = args[1:]
        action = rest[0] if rest and not rest[0].startswith("-") else "push"
        if action in ("list", "show"):
            return None
        return "git stash " + action
    if command == "commit":
        return "git commit"
    if command == "reset":
        _, long, _, _ = _scan(args[1:])
        if "--hard" in long:
            return "git reset --hard"
        if "--merge" in long:
            return "git reset --merge"
        return None
    if command == "clean":
        short, long, _, _ = _scan(args[1:], ("e",), ("--exclude",))
        if "n" in short or "--dry-run" in long:
            return None
        return "git clean"
    if command == "restore":
        short, long, _, _ = _scan(args[1:], ("s", "U"), ("--source", "--conflict"))
        staged = "S" in short or "--staged" in long
        worktree = "W" in short or "--worktree" in long
        if worktree or not staged:
            return "git restore"
        return None
    if command == "switch":
        short, long, _, _ = _scan(args[1:], ("c", "C"), ("--create", "--force-create", "--orphan"))
        if "f" in short or "--force" in long or "--discard-changes" in long:
            return "git switch --discard-changes"
        return None
    if command == "checkout":
        short, long, words, trailing = _scan(args[1:], ("b", "B"), ("--conflict", "--orphan"))
        if trailing:
            return "git checkout of files"
        if ("f" in short or "p" in short or "--force" in long or "--patch" in long
                or "--ours" in long or "--theirs" in long
                or any(o == "--pathspec-from-file" or o.startswith("--pathspec-from-file=") for o in long)):
            return "git checkout of files"
        if ("b" in short or "B" in short or "d" in short or "t" in short
                or any(o in ("--detach", "--track", "--no-track") or o == "--orphan" or o.startswith("--orphan=")
                       for o in long)):
            return None
        if len(words) >= 2:
            return "git checkout of files"
        if len(words) == 1 and is_path(words[0]):
            return "git checkout of files"
        return None
    if command in ("pull", "rebase", "merge"):
        _, long, _, _ = _scan(args[1:])
        if "--autostash" in long:
            return "git " + command + " --autostash"
        return None
    return None
