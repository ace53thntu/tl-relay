from __future__ import annotations
import argparse
import collections
import concurrent.futures
import contextlib
import hashlib
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile

import merge_config
import merge_git
import red_profile

RECORD_KINDS = ("final-review", "task-review", "doc-review")
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
PR_NUMBER = re.compile(r"[0-9]+")
GREEN = ("SUCCESS", "NEUTRAL", "SKIPPED")
OPINIONS = ("APPROVED", "CHANGES_REQUESTED")
DOCUMENT_SUFFIXES = (".md", ".html", ".extras.json")
PR_FIELDS = "state,isDraft,baseRefName,headRefOid,statusCheckRollup,reviewDecision,reviews"
EXIT_CODES = {"pass": 0, "merged": 0, "refused": 1, "error": 2}
PLACE_VARIABLES = ("HOME", "SHELL", "TMPDIR", "XDG_CONFIG_HOME", "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSL_CERT_FILE")
SENT_MERGE = "the merge was sent, and it may still happen"
TIMEOUT_SECONDS = 900
TIMEOUT_CODE = 124
WORKERS = 4


class GateError(Exception):
    pass


def gh(worktree: str, *args: str) -> str:
    with _gate_folder(_top_folder(worktree)) as folder:
        done = subprocess.run(["gh", *args], cwd=folder, capture_output=True, text=True,
                              env=merge_git.clean_env())
    if done.returncode:
        raise GateError(f"gh {' '.join(args[:2])} failed: {done.stderr.strip()}")
    return done.stdout


def view(worktree: str, pr: str, slug: str = None) -> dict:
    slug = slug or merge_git.slug(worktree)
    return json.loads(gh(worktree, "pr", "view", pr, "--repo", slug, "--json", PR_FIELDS))


def _changes_requested(pr: dict) -> bool:
    opinions = {}
    for position, review in enumerate(pr["reviews"]):
        if review["state"] in OPINIONS:
            opinions[(review["author"] or {}).get("login") or position] = review["state"]
    return pr["reviewDecision"] == "CHANGES_REQUESTED" or "CHANGES_REQUESTED" in opinions.values()


def pr_reasons(pr: dict, branch: str, head: str) -> list:
    reasons = []
    if pr["state"] != "OPEN" or pr["isDraft"]:
        reasons.append("the pull request is not open and ready")
    if pr["baseRefName"] != branch:
        reasons.append(f"the pull request targets {pr['baseRefName']}, not {branch}")
    if pr["headRefOid"] != head:
        reasons.append("the pull request head is not the worktree HEAD")
    for check in pr["statusCheckRollup"]:
        if (check.get("conclusion") or check.get("state")) not in GREEN:
            reasons.append(f"GitHub check not green: {check.get('name') or check.get('context')}")
    if _changes_requested(pr):
        reasons.append("a reviewer requested changes")
    return reasons


def _within(path: str, top: str) -> bool:
    real = pathlib.Path(os.path.realpath(path))
    return any(os.path.exists(place) and os.path.samefile(place, top) for place in (real, *real.parents))


def _top_folder(worktree: str) -> str:
    start = pathlib.Path(os.path.realpath(worktree))
    return str(next((place for place in (start, *start.parents) if os.path.lexists(place / ".git")), start))


def _reduce_path(top: str) -> None:
    search = os.environ.get("PATH", os.defpath).split(os.pathsep)
    kept = [entry for entry in search if os.path.isabs(entry) and not _within(entry, top)]
    if not kept:
        raise GateError("PATH holds no absolute folder outside the worktree")
    os.environ["PATH"] = os.pathsep.join(kept)


def _enter(worktree: str) -> str:
    found = _top_folder(worktree)
    _reduce_path(found)
    top = merge_git.line(worktree, "rev-parse", "--show-toplevel")
    if not os.path.samefile(top, found):
        raise GateError("git names another top folder than the one that holds .git")
    return top


def _refuse_outer_repository(top: str) -> None:
    for place in pathlib.Path(os.path.realpath(top)).parents:
        if os.path.lexists(place / ".git"):
            raise GateError(f"the worktree lies inside another repository: {place}")


def _refuse_worktree_variables(top: str) -> None:
    places = [(name, value) for name, value in merge_git.command_env().items() if name != "PATH" and os.sep in value]
    places += [(name, os.environ.get(name)) for name in PLACE_VARIABLES]
    places += [("SSL_CERT_DIR", folder) for folder in os.environ.get("SSL_CERT_DIR", "").split(os.pathsep)]
    for name, value in places:
        if value and _within(os.path.join(top, value), top):
            raise GateError(f"{name} leads into the worktree under test")


@contextlib.contextmanager
def _gate_folder(top: str):
    folder = tempfile.mkdtemp(prefix=".merge-gate-", dir=os.path.dirname(top))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _refuse_own_config(config: str, top: str) -> None:
    path = os.path.join(os.getcwd(), config)
    if path != os.path.realpath(path):
        raise GateError("the config path must hold no symbolic link and no ..")
    if _within(path, top):
        raise GateError("the config lies inside the worktree under test")


def _read_record(repository: str, path: str) -> dict:
    record = json.loads(pathlib.Path(path).read_text())
    if not isinstance(record, dict) or record.get("kind") not in RECORD_KINDS:
        raise GateError(f"the review record needs a kind out of {', '.join(RECORD_KINDS)}")
    for key in ("base", "head"):
        commit = str(record.get(key))
        if not COMMIT_ID.fullmatch(commit) or merge_git.line(
                repository, "rev-parse", "--verify", f"{commit}^{{commit}}") != commit:
            raise GateError(f"the review record needs a full commit id as {key}, got {record.get(key)!r}")
    return record


def _matches(path: str, patterns: list) -> bool:
    lowered = [pattern.lower() for pattern in patterns]
    return red_profile.matches(path, patterns) or red_profile.matches(path.lower(), lowered)


def _change_reasons(repository: str, rule: merge_config.Rule, record: dict, tip: str, head: str) -> list:
    paths = merge_git.changed_paths(repository, tip, head)
    reasons = [] if paths else ["the branch changes nothing"]
    reasons += [f"protected path: {path}" for path in paths if _matches(path, rule.protected)]
    reasons += [f"no behaviour PASS: {path}" for path in paths if _matches(path, rule.evaluated)]
    if record["kind"] == "doc-review" and not all(path.endswith(DOCUMENT_SUFFIXES) for path in paths):
        reasons.append("a doc-review record covers documents only")
    if merge_git.change(repository, record["base"], record["head"]) != merge_git.change(repository, tip, head):
        reasons.append("the review record covers another change")
    links = merge_git.links(repository, tip) | merge_git.links(repository, head)
    reasons += [f"link or submodule: {path}" for path in paths if path in links]
    return reasons


def _clean_copies(repository: str, commits: list) -> list:
    folder = tempfile.mkdtemp(dir=os.path.dirname(repository))
    copies = []
    for index, commit in enumerate(commits):
        path = os.path.join(folder, str(index), os.path.basename(repository))
        merge_git.git(repository, "worktree", "add", "-q", "--detach", path, commit)
        copies.append(path)
    return copies


def _paths_on_disk(root: bytes) -> set:
    found = set()
    for folder, folders, names in os.walk(root):
        links = [name for name in folders if os.path.islink(os.path.join(folder, name))]
        found.update(os.path.relpath(os.path.join(folder, name), root) for name in names + links)
    return found - {b".git"}


def _holds_blob(path: bytes, mode: bytes, object_id: str) -> bool:
    is_link = os.path.islink(path)
    if is_link != (mode == b"120000"):
        return False
    if is_link:
        data = os.readlink(path)
    else:
        with open(path, "rb") as file:
            data = file.read()
    digest = hashlib.sha256 if len(object_id) == 64 else hashlib.sha1
    return digest(b"blob %d\0" % len(data) + data).hexdigest() == object_id


def _require_complete(copy: str, commit: str, entries: list) -> None:
    root = os.fsencode(copy)
    expected = {path: (mode, object_id) for mode, object_id, path in entries}
    on_disk = _paths_on_disk(root)
    differing = on_disk.symmetric_difference(expected)
    differing.update(path for path in on_disk.intersection(expected)
                     if not _holds_blob(os.path.join(root, path), *expected[path]))
    if differing:
        raise GateError(f"the copy of {commit} is not complete: {os.fsdecode(min(differing))}")


def _end_group(process: subprocess.Popen) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(process.pid, signal.SIGKILL)
    process.wait()


def _run_command(command: list, copy: str) -> tuple:
    with tempfile.TemporaryFile() as output:
        process = subprocess.Popen(["nice", "-n", "19", *command], cwd=copy, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                                   env={**merge_git.command_env(), "PWD": copy})
        try:
            code = process.wait(TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            code = TIMEOUT_CODE
        finally:
            _end_group(process)
        output.seek(0)
        return code, os.fsdecode(output.read())


def _check_reason(command: list, code: int, output: str) -> str:
    lines = output.strip().splitlines()
    return f"check failed ({code}): {' '.join(command)}: {lines[-1] if lines else ''}"


def _compare_reasons(command: list, base: tuple, head: tuple) -> list:
    (base_code, base_output), (head_code, head_output) = base, head
    if {base_code, head_code} - {0, 1} or (head_code == 1 and not head_output.strip()):
        return [f"compare gave no result: {' '.join(command)}"]
    reasons = []
    if head_code == 1 and base_code == 0:
        reasons.append(f"compare fails on the branch only: {' '.join(command)}")
    new_lines = collections.Counter(head_output.splitlines()) - collections.Counter(base_output.splitlines())
    return reasons + [f"new line from compare: {line}" for line in new_lines]


def command_reasons(repository: str, rule: merge_config.Rule, tip: str, head: str) -> list:
    compared = [rule.compare, rule.compare] if rule.compare else []
    commands = [*rule.checks, *compared]
    commits = [head] * len(rule.checks) + ([head, tip] if compared else [])
    trees = {commit: merge_git.tree(repository, commit) for commit in (head, tip)}
    for commit, entries in trees.items():
        for path in merge_git.filtered(repository, commit, [path for _, _, path in entries]):
            raise GateError(f"a content filter applies to {path}")
    copies = _clean_copies(repository, commits)
    with concurrent.futures.ThreadPoolExecutor(WORKERS) as pool:
        list(pool.map(_require_complete, copies, commits, [trees[commit] for commit in commits]))
        runs = list(pool.map(_run_command, commands, copies))
    checked = len(rule.checks)
    reasons = [_check_reason(check, *run) for check, run in zip(rule.checks, runs) if run[0]]
    if compared:
        head_run, base_run = [(code, output.replace(copy, ""))
                              for (code, output), copy in zip(runs[checked:], copies[checked:])]
        reasons += _compare_reasons(rule.compare, base_run, head_run)
    return reasons


def _result(verdict: str, repo, head, reasons: list) -> dict:
    return {"verdict": verdict, "repo": repo, "head": head, "reasons": reasons}


def decide(args) -> dict:
    if not PR_NUMBER.fullmatch(args.pr):
        raise GateError(f"--pr takes a number only, got {args.pr!r}")
    top = _enter(args.worktree)
    _refuse_outer_repository(top)
    _refuse_own_config(args.config, top)
    _refuse_worktree_variables(top)
    repo = merge_git.repo_name(top)
    head = merge_git.line(top, "rev-parse", "HEAD")
    rule = merge_config.load(args.config, repo)
    if rule is None:
        return _result("refused", repo, head, [f"autonomy does not let the agent merge in {repo}"])
    origin = merge_git.origin(top)
    args.slug = merge_git.slug(top)
    with _gate_folder(top) as folder:
        repository = os.path.join(folder, os.path.basename(top))
        merge_git.borrow(top, repository)
        record = _read_record(repository, args.record)
        branch = args.branch = merge_git.default_branch(repository, origin)
        tip = merge_git.fetch(repository, origin, branch)
        reasons = pr_reasons(view(top, args.pr, args.slug), branch, head)
        if merge_git.line(repository, "merge-base", tip, head) != tip:
            reasons.append(f"the branch is not rebased on {branch}")
        else:
            reasons += _change_reasons(repository, rule, record, tip, head)
        if not reasons:
            reasons = command_reasons(repository, rule, tip, head)
            second = tempfile.mkdtemp(dir=folder)
            merge_git.borrow(top, second)
            if merge_git.fetch(second, origin, branch) != tip:
                reasons.append(f"{branch} moved while the checks ran")
            reasons += pr_reasons(view(top, args.pr, args.slug), branch, head)
    return _result("refused" if reasons else "pass", repo, head, reasons)


def merge(args, head: str) -> None:
    command = ("pr", "merge", args.pr, "--repo", args.slug)
    causes = []
    try:
        gh(args.worktree, *command, "--squash", "--match-head-commit", head)
    except Exception as error:
        causes.append(str(error))
    try:
        pr = view(args.worktree, args.pr, args.slug)
        state = pr["state"]
    except Exception as error:
        state = None
        causes.append(str(error))
    if state == "MERGED":
        if pr["headRefOid"] == head and pr["baseRefName"] == args.branch:
            return
        causes.append(f"the pull request merged {pr['headRefOid']} into {pr['baseRefName']}, not the checked commit")
    else:
        if state:
            causes.append(f"the pull request is {state} after the merge, not MERGED")
        try:
            gh(args.worktree, *command, "--disable-auto")
        except Exception as error:
            causes.append(str(error))
    raise GateError("; ".join(causes))


def _merge_result(args, repo: str, head: str) -> dict:
    try:
        merge(args, head)
    except Exception as error:
        return _result("error", repo, head, [f"{SENT_MERGE}: {error}"])
    return _result("merged", repo, head, [])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["check", "merge"])
    for option in ("--config", "--worktree", "--pr", "--record"):
        parser.add_argument(option, required=True)
    args = parser.parse_args()
    try:
        result = decide(args)
        if args.command == "merge" and result["verdict"] == "pass":
            result = _merge_result(args, result["repo"], result["head"])
    except Exception as error:
        result = _result("error", None, None, [str(error) or type(error).__name__])
    print(json.dumps(result))
    return EXIT_CODES[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
