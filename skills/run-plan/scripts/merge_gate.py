from __future__ import annotations
import argparse
import json
import os
import pathlib
import re
import subprocess
import sys

import merge_config
import merge_git
import red_profile

RECORD_KINDS = ("final-review", "task-review", "doc-review")
COMMIT_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
PR_NUMBER = re.compile(r"[0-9]+")
REPOSITORY_VARIABLES = ("GH_REPO", "GH_HOST")
GREEN = ("SUCCESS", "NEUTRAL", "SKIPPED")
OPINIONS = ("APPROVED", "CHANGES_REQUESTED")
DOCUMENT_SUFFIXES = (".md", ".html", ".extras.json")
PR_FIELDS = "state,isDraft,baseRefName,headRefOid,statusCheckRollup,reviewDecision,reviews"
EXIT_CODES = {"pass": 0, "refused": 1, "error": 2}


class GateError(Exception):
    pass


def gh(worktree: str, *args: str) -> str:
    env = {key: value for key, value in merge_git.clean_env().items() if key not in REPOSITORY_VARIABLES}
    done = subprocess.run(["gh", *args], cwd=worktree, capture_output=True, text=True, env=env)
    if done.returncode:
        raise GateError(f"gh {' '.join(args[:2])} failed: {done.stderr.strip()}")
    return done.stdout


def view(worktree: str, pr: str) -> dict:
    return json.loads(gh(worktree, "pr", "view", pr, "--repo", merge_git.slug(worktree), "--json", PR_FIELDS))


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


def _refuse_own_config(config: str, top: str) -> None:
    path = os.path.join(os.getcwd(), config)
    if path != os.path.realpath(path):
        raise GateError("the config path must hold no symbolic link and no ..")
    if any(os.path.samefile(parent, top) for parent in pathlib.Path(path).parents):
        raise GateError("the config lies inside the worktree under test")


def _read_record(worktree: str, path: str) -> dict:
    record = json.loads(pathlib.Path(path).read_text())
    if not isinstance(record, dict) or record.get("kind") not in RECORD_KINDS:
        raise GateError(f"the review record needs a kind out of {', '.join(RECORD_KINDS)}")
    for key in ("base", "head"):
        commit = str(record.get(key))
        if not COMMIT_ID.fullmatch(commit) or merge_git.line(
                worktree, "rev-parse", "--verify", f"{commit}^{{commit}}") != commit:
            raise GateError(f"the review record needs a full commit id as {key}, got {record.get(key)!r}")
    return record


def _matches(path: str, patterns: list) -> bool:
    lowered = [pattern.lower() for pattern in patterns]
    return red_profile.matches(path, patterns) or red_profile.matches(path.lower(), lowered)


def _change_reasons(worktree: str, rule: merge_config.Rule, record: dict, tip: str, head: str) -> list:
    paths = merge_git.changed_paths(worktree, tip, head)
    reasons = [] if paths else ["the branch changes nothing"]
    reasons += [f"protected path: {path}" for path in paths if _matches(path, rule.protected)]
    reasons += [f"no behaviour PASS: {path}" for path in paths if _matches(path, rule.evaluated)]
    if record["kind"] == "doc-review" and not all(path.endswith(DOCUMENT_SUFFIXES) for path in paths):
        reasons.append("a doc-review record covers documents only")
    if merge_git.change(worktree, record["base"], record["head"]) != merge_git.change(worktree, tip, head):
        reasons.append("the review record covers another change")
    links = merge_git.links(worktree, tip) | merge_git.links(worktree, head)
    reasons += [f"link or submodule: {path}" for path in paths if path in links]
    return reasons


def _result(verdict: str, repo, head, reasons: list) -> dict:
    return {"verdict": verdict, "repo": repo, "head": head, "reasons": reasons}


def decide(args) -> dict:
    if not PR_NUMBER.fullmatch(args.pr):
        raise GateError(f"--pr takes a number only, got {args.pr!r}")
    top = merge_git.line(args.worktree, "rev-parse", "--show-toplevel")
    _refuse_own_config(args.config, top)
    repo = merge_git.repo_name(top)
    head = merge_git.line(top, "rev-parse", "HEAD")
    rule = merge_config.load(args.config, repo)
    if rule is None:
        return _result("refused", repo, head, [f"autonomy does not let the agent merge in {repo}"])
    record = _read_record(top, args.record)
    branch = merge_git.default_branch(top)
    tip = merge_git.fetch(top, branch)
    reasons = pr_reasons(view(top, args.pr), branch, head)
    if merge_git.line(top, "merge-base", tip, head) != tip:
        reasons.append(f"the branch is not rebased on {branch}")
    else:
        reasons += _change_reasons(top, rule, record, tip, head)
    return _result("refused" if reasons else "pass", repo, head, reasons)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["check"])
    for option in ("--config", "--worktree", "--pr", "--record"):
        parser.add_argument(option, required=True)
    args = parser.parse_args()
    try:
        result = decide(args)
    except Exception as error:
        result = _result("error", None, None, [str(error) or type(error).__name__])
    print(json.dumps(result))
    return EXIT_CODES[result["verdict"]]


if __name__ == "__main__":
    sys.exit(main())
