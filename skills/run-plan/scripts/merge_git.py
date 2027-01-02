from __future__ import annotations
import os
import re
import subprocess

DIFF_FLAGS = ("--no-renames", "--ignore-submodules=none")
NO_FILTER = (b"unspecified", b"unset")
LINK_MODES = (b"120000", b"160000")
NETWORK_COMMANDS = ("ls-remote", "fetch")
COMMAND_VARIABLES = ("PATH", "HOME", "USER", "LOGNAME", "SHELL", "TERM", "TMPDIR", "LANG")
PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")
GATE_VARIABLES = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN", "XDG_CONFIG_HOME",
                  "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSL_CERT_FILE", "SSL_CERT_DIR", *PROXY_VARIABLES,
                  *map(str.lower, PROXY_VARIABLES))


class GitError(Exception):
    pass


def command_env() -> dict:
    return {key: value for key, value in os.environ.items() if key in COMMAND_VARIABLES or key.startswith("LC_")}


def clean_env() -> dict:
    return {**command_env(), **{key: os.environ[key] for key in GATE_VARIABLES if key in os.environ}}


def git(worktree: str, *args: str, stdin: bytes = b"") -> bytes:
    env = clean_env()
    command = ["git", "-C", worktree]
    if args[0] in NETWORK_COMMANDS:
        command += ["--git-dir=.", "-c", f"core.hooksPath={os.devnull}"]
    else:
        command += ["-c", f"core.attributesFile={os.devnull}"]
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_ATTR_NOSYSTEM="1")
    done = subprocess.run([*command, *args], input=stdin, capture_output=True, env=env)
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


def filtered(repository: str, commit: str, paths: list) -> list:
    listing = git(repository, "check-attr", "-z", "--stdin", f"--source={commit}", "filter",
                  stdin=b"".join(path + b"\0" for path in paths))
    fields = listing.split(b"\0")[:-1]
    return [os.fsdecode(path) for path, value in zip(fields[::3], fields[2::3]) if value not in NO_FILTER]


def links(worktree: str, commit: str) -> set:
    return {os.fsdecode(path) for mode, _, path in tree(worktree, commit) if mode in LINK_MODES}


def change(worktree: str, base: str, head: str) -> bytes:
    return git(worktree, "diff-tree", "-r", "-z", *DIFF_FLAGS, base, head)
