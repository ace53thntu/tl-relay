#!/usr/bin/env python3
from __future__ import annotations
import argparse
import json
import pathlib
import subprocess
import sys
from typing import Sequence

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import red_profile
import red_report
import red_run

EXITS: dict = {
    "red": 0,
    "born_green": 0,
    "proven": 0,
    "exempt": 0,
    "not_red": 1,
    "failed": 1,
    "error": 2,
    "unchecked": 3,
}


def _resolve(worktree: str, revision: str) -> str:
    return red_run.git(worktree, "rev-parse", "--verify", f"{revision}^{{commit}}").strip()


def _start(worktree: str, base: str) -> tuple:
    base_hash = _resolve(worktree, base)
    head_hash = _resolve(worktree, "HEAD")
    try:
        red_run.git(worktree, "merge-base", "--is-ancestor", base_hash, head_hash)
    except red_run.RunError:
        raise red_run.RunError(f"base {base} is not an ancestor of HEAD") from None
    return base_hash, head_hash


def _parents(worktree: str, commit: str) -> list:
    parts = red_run.git(worktree, "rev-list", "--parents", "-n", "1", commit).split()
    return parts[1:]


def _mark_info(worktree: str, commit: str, profile: red_profile.Profile) -> tuple:
    parents = _parents(worktree, commit)
    if len(parents) > 1:
        return "the commit is a merge", []
    if not parents:
        return "the commit has no parent", []
    changes = red_run.changed(worktree, parents[0], commit)
    tests = []
    bad = ""
    for path, status in sorted(changes.items()):
        if profile.is_test(path) and status in ("A", "M"):
            tests.append(path)
        elif status != "A" and not bad:
            bad = path
    if not tests:
        return "the commit adds or changes no test file", []
    if bad:
        return f"{bad} is not a new file", []
    return "", tests


def mark_problem(worktree: str, commit: str, profile: red_profile.Profile) -> str:
    return _mark_info(worktree, commit, profile)[0]


def _failed_at(worktree: str, base: str, failing: list, profile: red_profile.Profile) -> set:
    files = sorted({case.file for case in failing if red_run.exists(worktree, base, case.file)})
    if not files:
        return set()
    report = red_run.run_tests(worktree, base, files, profile)
    return {(case.file, case.name) for case in report.cases if case.outcome in ("assertion", "thrown")}


def check_mark(worktree: str, base: str, profile: red_profile.Profile) -> dict:
    base_hash, head_hash = _start(worktree, base)
    problem, changed_tests = _mark_info(worktree, head_hash, profile)
    output = {
        "result": "not_red",
        "red": [],
        "problems": [],
        "failing_before": [],
        "not_run": [path for path in changed_tests if profile.is_unrun_test(path)],
    }
    if problem:
        output["problems"] = [{"error": problem}]
        return output
    runnable = [path for path in changed_tests if profile.is_runnable(path)]
    if not runnable:
        output["result"] = "unchecked"
        return output
    report = red_run.run_tests(worktree, head_hash, runnable, profile)
    if not report.load_failures and all(case.outcome == "skipped" for case in report.cases):
        output["problems"] = [{"error": "no test ran"}]
        return output
    problems = [{"file": path, "error": message} for path, message in sorted(report.load_failures.items())]
    failing = [case for case in report.cases if case.outcome in ("assertion", "thrown")]
    failed_before = _failed_at(worktree, base_hash, failing, profile)
    red = []
    failing_before = []
    thrown = False
    for case in failing:
        row = {"file": case.file, "name": case.name, "error": case.message}
        if (case.file, case.name) in failed_before:
            failing_before.append(row)
        elif case.outcome == "assertion":
            red.append(row)
        else:
            thrown = True
            problems.append(row)
    output["red"] = red
    output["failing_before"] = failing_before
    output["problems"] = problems
    if report.load_failures or thrown:
        output["result"] = "not_red"
    elif red:
        output["result"] = "red"
    else:
        output["result"] = "born_green"
    return output


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="red_check.py")
    commands = parser.add_subparsers(dest="command", required=True)
    mark = commands.add_parser("mark")
    mark.add_argument("--worktree", required=True)
    mark.add_argument("--base", required=True)
    mark.add_argument("--profile", required=True)
    args = parser.parse_args(argv)
    try:
        profile = red_profile.load(args.profile)
        output = check_mark(args.worktree, args.base, profile)
    except (red_profile.ProfileError, red_report.ReportError, red_run.RunError,
            subprocess.SubprocessError, OSError) as error:
        output = {"result": "error", "message": str(error)}
    print(json.dumps(output))
    return EXITS[output["result"]]


if __name__ == "__main__":
    sys.exit(main())
