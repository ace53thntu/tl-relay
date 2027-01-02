from __future__ import annotations
import os
import re
import subprocess

DIFF_FLAGS = ("--no-renames", "--ignore-submodules=none")
LINK_MODES = (b"120000", b"160000")
NETWORK_COMMANDS = ("ls-remote", "fetch")


class GitError(Exception):
    pass


def clean_env() -> dict:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def git(worktree: str, *args: str) -> bytes:
    env = clean_env()
    command = ["git", "-C", worktree]
    if args[0] in NETWORK_COMMANDS:
        command.append("--git-dir=.")
    else:
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    done = subprocess.run([*command, *args], stdin=subprocess.DEVNULL, capture_output=True, env=env)
    if done.returncode:
        raise GitError(f"git {args[0]} failed: {done.stderr.decode(errors='replace').strip()}")
    return done.stdout


def line(worktree: str, *args: str) -> str:
    return os.fsdecode(git(worktree, *args)).rstrip("\n")


def borrow(worktree: str, repository: str) -> None:
    object_format = line(worktree, "rev-parse", "--show-object-format")
    objects = line(worktree, "rev-parse", "--path-format=absolute", "--git-path", "objects")
    git(os.path.dirname(repository), "init", "-q", "--bare", "--template=",
        f"--object-format={object_format}", repository)
    with open(os.path.join(repository, "objects", "info", "alternates"), "wb") as file:
        file.write(os.fsencode(objects) + b"\n")


def _configured_url(worktree: str) -> str:
    listing = git(worktree, "config", "--local", "--no-includes", "-z", "--list")
    entries = [entry.partition(b"\n") for entry in listing.split(b"\0")]
    urls = [value for key, _, value in entries if key == b"remote.origin.url"]
    if len(urls) != 1 or not urls[0]:
        raise GitError("origin needs exactly one URL")
    return os.fsdecode(urls[0])


def origin(top: str) -> str:
    url = _configured_url(top)
    return url if ":" in url.split("/")[0] else os.path.join(top, url)


def slug(worktree: str) -> str:
    segments = [segment for segment in re.split(r"[/:]", _configured_url(worktree)) if segment]
    if len(segments) < 2:
        raise GitError("origin names no owner and repository")
    owner, name = segments[-2:]
    return f"{owner}/{name[:-len('.git')] if name.endswith('.git') else name}"


def repo_name(worktree: str) -> str:
    return slug(worktree).split("/")[1]


def default_branch(repository: str, url: str) -> str:
    listing = line(repository, "ls-remote", "--symref", "--", url, "HEAD")
    found = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", listing, re.MULTILINE)
    if not found:
        raise GitError("origin names no default branch")
    return found.group(1)


def fetch(repository: str, url: str, branch: str) -> str:
    ref = f"refs/remotes/origin/{branch}"
    git(repository, "fetch", "-q", "--no-tags", "--no-auto-maintenance", "--", url, f"+refs/heads/{branch}:{ref}")
    return line(repository, "rev-parse", "--verify", ref)


def changed_paths(worktree: str, base: str, head: str) -> list:
    listing = git(worktree, "diff", *DIFF_FLAGS, "--name-only", "-z", base, head)
    return [os.fsdecode(path) for path in listing.split(b"\0") if path]


def tree(worktree: str, commit: str) -> list:
    listing = git(worktree, "ls-tree", "-r", "-z", "--full-tree", commit)
    entries = []
    for entry in filter(None, listing.split(b"\0")):
        meta, _, path = entry.partition(b"\t")
        mode, _, object_id = meta.split()
        entries.append((mode, object_id.decode(), path))
    return entries


def links(worktree: str, commit: str) -> set:
    return {os.fsdecode(path) for mode, _, path in tree(worktree, commit) if mode in LINK_MODES}


def change(worktree: str, base: str, head: str) -> bytes:
    return git(worktree, "diff-tree", "-r", "-z", *DIFF_FLAGS, base, head)
