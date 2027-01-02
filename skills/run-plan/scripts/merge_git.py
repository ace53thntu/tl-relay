from __future__ import annotations
import os
import re
import subprocess

RANGE_FLAGS = ("--no-renames", "--ignore-submodules=none")


class GitError(Exception):
    pass


def clean_env() -> dict:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def git(worktree: str, *args: str, stdin: bytes = b"") -> bytes:
    done = subprocess.run(["git", "-C", worktree, *args], input=stdin, capture_output=True, env=clean_env())
    if done.returncode:
        raise GitError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def line(worktree: str, *args: str) -> str:
    return os.fsdecode(git(worktree, *args)).rstrip("\n")


def repo_name(worktree: str) -> str:
    url = line(worktree, "remote", "get-url", "origin").rstrip("/")
    name = re.split(r"[/:]", url)[-1]
    return name[:-len(".git")] if name.endswith(".git") else name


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
    listing = git(worktree, "diff", *RANGE_FLAGS, "--name-only", "-z", base, head)
    return [os.fsdecode(path) for path in listing.split(b"\0") if path]


def patch_id(worktree: str, base: str, head: str) -> bytes:
    diff = git(worktree, "diff", *RANGE_FLAGS, "--no-ext-diff", "--no-textconv", "--binary", "--full-index", base, head)
    return git(worktree, "patch-id", "--verbatim", stdin=diff).partition(b" ")[0]
