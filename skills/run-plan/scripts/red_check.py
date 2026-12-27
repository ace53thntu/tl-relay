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
        if profile.is_test(path):
            if status in ("A", "M"):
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


def _failed_at(worktree: str, base: str, head: str, failing: list, profile: red_profile.Profile) -> set:
    renamed = {new: old for old, new in red_run.renames(worktree, base, head).items()}
    wanted = {}
    for head_file in sorted({case.file for case in failing}):
        old_path = renamed.get(head_file, head_file)
        if red_run.exists(worktree, base, old_path):
            wanted[head_file] = old_path
    if not wanted:
        return set()
    report = red_run.run_tests(worktree, base, sorted(set(wanted.values())), profile)
    failed = {(case.file, case.name) for case in report.cases if case.outcome in ("assertion", "thrown")}
    return {(head_file, name) for head_file, old_path in wanted.items() for file, name in failed if file == old_path}


def check_mark(worktree: str, base: str, profile: red_profile.Profile) -> dict:
    base_hash, head_hash = _start(worktree, base)
    output = {
        "result": "not_red",
        "red": [],
        "problems": [],
        "failing_before": [],
        "not_run": [],
    }
    if head_hash == base_hash:
        output["problems"] = [{"error": "HEAD is the base, so no red mark is committed"}]
        return output
    problem, changed_tests = _mark_info(worktree, head_hash, profile)
    output["not_run"] = [path for path in changed_tests if profile.is_unrun_test(path)]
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
    failed_before = _failed_at(worktree, base_hash, head_hash, failing, profile)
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
    elif any(case.outcome == "passed" for case in report.cases):
        output["result"] = "born_green"
    else:
        output["result"] = "not_red"
        output["problems"] = [{"error": "every test that ran failed at the base"}]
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
