from __future__ import annotations
import os
import re
import subprocess
from typing import Optional

LINK_MODES = (b"120000", b"160000")


class GitError(Exception):
    pass


def clean_env() -> dict:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def _run(worktree: str, args: tuple, stdin: bytes = b"") -> subprocess.CompletedProcess:
    command = ["git", "--no-replace-objects", "-C", worktree, *args]
    return subprocess.run(command, input=stdin, capture_output=True, env=clean_env())


def _failure(args: tuple, done: subprocess.CompletedProcess) -> GitError:
    return GitError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")


def git(worktree: str, *args: str, stdin: bytes = b"") -> bytes:
    done = _run(worktree, args, stdin)
    if done.returncode:
        raise _failure(args, done)
    return done.stdout


def line(worktree: str, *args: str) -> str:
    return os.fsdecode(git(worktree, *args)).rstrip("\n")


def slug(worktree: str) -> str:
    url = line(worktree, "remote", "get-url", "origin")
    segments = [segment for segment in re.split(r"[/:]", url) if segment]
    if len(segments) < 2:
        raise GitError("origin names no owner and repository")
    owner, name = segments[-2:]
    return f"{owner}/{name[:-len('.git')] if name.endswith('.git') else name}"


def repo_name(worktree: str) -> str:
    return slug(worktree).split("/")[1]


def default_branch(worktree: str) -> str:
    listing = line(worktree, "ls-remote", "--symref", "origin", "HEAD")
    found = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", listing, re.MULTILINE)
    if not found:
        raise GitError("origin names no default branch")
    return found.group(1)


def fetch(worktree: str, branch: str) -> str:
    ref = f"refs/remotes/origin/{branch}"
    git(worktree, "fetch", "-q", "--no-tags", "origin", f"+refs/heads/{branch}:{ref}")
    return line(worktree, "rev-parse", "--verify", ref)


def changed_paths(worktree: str, base: str, head: str) -> list:
    listing = git(worktree, "diff", "--no-renames", "--ignore-submodules=none", "--name-only", "-z", base, head)
    return [os.fsdecode(path) for path in listing.split(b"\0") if path]


def links(worktree: str, commit: str) -> set:
    entries = git(worktree, "ls-tree", "-r", "-z", "--full-tree", commit).split(b"\0")
    return {os.fsdecode(entry.partition(b"\t")[2]) for entry in entries if entry.startswith(LINK_MODES)}


def tree(worktree: str, commit: str) -> str:
    return line(worktree, "rev-parse", "--verify", f"{commit}^{{tree}}")


def replayed_tree(worktree: str, base: str, onto: str, head: str) -> Optional[str]:
    args = ("merge-tree", "--write-tree", f"--merge-base={base}", onto, head)
    done = _run(worktree, args)
    if done.returncode == 1:
        return None
    if done.returncode:
        raise _failure(args, done)
    return os.fsdecode(done.stdout).partition("\n")[0]
