#!/usr/bin/env python3
from __future__ import annotations
import argparse
import difflib
import json
import os
import pathlib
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
    top = red_run.git(worktree, "rev-parse", "--show-toplevel").strip()
    if os.path.realpath(worktree) != os.path.realpath(top):
        raise red_run.RunError(f"{worktree} is not the top folder of the worktree {top}")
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
        if profile.is_runnable(old_path) and red_run.exists(worktree, base, old_path):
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
        "skipped": [],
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
        output["not_run"] = [path for path in changed_tests if red_run.exists(worktree, head_hash, path)]
        output["result"] = "unchecked"
        return output
    report = red_run.run_tests(worktree, head_hash, runnable, profile)
    output["skipped"] = [{"file": case.file, "name": case.name} for case in report.cases if case.outcome == "skipped"]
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


def _changed_tests(worktree: str, old: str, new: str, profile: red_profile.Profile) -> list:
    renamed = red_run.renames(worktree, old, new)
    paths = set()
    for path in red_run.changed(worktree, old, new):
        if profile.is_test(path):
            paths.add(renamed.get(path, path))
    return sorted(paths)


def _parent(worktree: str, commit: str) -> str:
    return red_run.git(worktree, "rev-parse", f"{commit}^").strip()


def _mark_tests(worktree: str, commit: str, profile: red_profile.Profile) -> list:
    changes = red_run.changed(worktree, _parent(worktree, commit), commit)
    return sorted(path for path, status in changes.items()
                  if profile.is_test(path) and status in ("A", "M"))


def _mark_records(worktree: str, base: str, head: str, profile: red_profile.Profile) -> tuple:
    commits = red_run.git(worktree, "rev-list", "--reverse", "--first-parent", f"{base}..{head}").split()
    marks = [commit for commit in commits if not mark_problem(worktree, commit, profile)]
    records = []
    unrun = []
    for mark in marks:
        renamed = red_run.renames(worktree, mark, head)
        tests = _mark_tests(worktree, mark, profile)
        files = [path for path in tests if profile.is_runnable(path)]
        if not files:
            for path in tests:
                head_path = renamed.get(path, path)
                if red_run.exists(worktree, head, head_path):
                    unrun.append(head_path)
        report = red_run.run_tests(worktree, mark, files, profile)
        mapped_cases = [case._replace(file=renamed.get(case.file, case.file)) for case in report.cases]
        load_failures = {renamed.get(path, path): message for path, message in report.load_failures.items()}
        mapped = red_report.Report(mapped_cases, load_failures)
        cases = {(case.file, case.name): case for case in mapped_cases}
        head_files = sorted({renamed.get(path, path) for path in files})
        records.append((mark, head_files, mapped, cases))
    return marks, records, unrun


TEXT_LIMIT = 300


def _is_binary(lines: list) -> bool:
    return any("\x00" in line for line in lines)


def _deleted_lines(older: list) -> list:
    if _is_binary(older):
        return [(1, "binary file")]
    return [(index + 1, line.strip()[:TEXT_LIMIT]) for index, line in enumerate(older)]


def _removed_lines(older: list, newer: list) -> list:
    if older == newer:
        return []
    if _is_binary(older) or _is_binary(newer):
        return [(1, "binary file")]
    matcher = difflib.SequenceMatcher(a=older, b=newer, autojunk=False)
    rows = []
    for tag, start, end, _, _ in matcher.get_opcodes():
        if tag in ("delete", "replace"):
            rows.extend((index + 1, older[index].strip()[:TEXT_LIMIT]) for index in range(start, end))
    return rows


def _commit_test_lines(worktree: str, commit: str, profile: red_profile.Profile) -> list:
    parent = _parent(worktree, commit)
    renamed = red_run.renames(worktree, parent, commit)
    rows = []
    for path, status in sorted(red_run.changed(worktree, parent, commit).items()):
        if status == "M":
            if profile.is_test(path):
                older = red_run.file_lines(worktree, parent, path)
                newer = red_run.file_lines(worktree, commit, path)
                rows.extend({"file": path, "line": number, "text": text}
                            for number, text in _removed_lines(older, newer))
        elif status == "D":
            if path in renamed:
                new_path = renamed[path]
                if profile.is_test(new_path):
                    older = red_run.file_lines(worktree, parent, path)
                    newer = red_run.file_lines(worktree, commit, new_path)
                    rows.extend({"file": new_path, "line": number, "text": text}
                                for number, text in _removed_lines(older, newer))
                elif profile.is_test(path):
                    older = red_run.file_lines(worktree, parent, path)
                    rows.extend({"file": path, "line": number, "text": text}
                                for number, text in _deleted_lines(older))
            elif profile.is_test(path):
                older = red_run.file_lines(worktree, parent, path)
                rows.extend({"file": path, "line": number, "text": text}
                            for number, text in _deleted_lines(older))
    return sorted(rows, key=lambda row: (row["file"], row["line"]))


def _changed_test_lines(worktree: str, base: str, head: str, profile: red_profile.Profile) -> list:
    commits = red_run.git(worktree, "rev-list", "--reverse", "--first-parent", f"{base}..{head}").split()
    rows = []
    for commit in commits:
        rows.extend(_commit_test_lines(worktree, commit, profile))
    return rows


def _source_changed(worktree: str, old: str, new: str, profile: red_profile.Profile) -> bool:
    return any(profile.is_source(path) for path in red_run.changed(worktree, old, new))


def _has_red_run(worktree: str, records: list, head: str, key: tuple, profile: red_profile.Profile) -> bool:
    for index, (mark, _, _, cases) in enumerate(records):
        case = cases.get(key)
        if case is None or case.outcome != "assertion":
            continue
        target = head
        for later, _, _, later_cases in records[index + 1:]:
            passed = later_cases.get(key)
            if passed is not None and passed.outcome == "passed":
                target = _parent(worktree, later)
                break
        if _source_changed(worktree, mark, target, profile):
            return True
    return False


def _touch_error(records: list, key: tuple) -> str | None:
    file, _ = key
    last = None
    for record in records:
        if file in record[1]:
            last = record
    if last is None:
        return None
    _, _, report, cases = last
    if file in report.load_failures:
        return report.load_failures[file]
    case = cases.get(key)
    if case is not None and case.outcome == "thrown":
        return case.message
    return None


def _last_ran_passed(records: list, key: tuple) -> bool:
    last = None
    for _, _, _, cases in records:
        case = cases.get(key)
        if case is not None and case.outcome != "skipped":
            last = case
    return last is not None and last.outcome == "passed"


def check_task(worktree: str, base: str, profile: red_profile.Profile, exempt: str = "") -> dict:
    base_hash, head_hash = _start(worktree, base)
    changes = red_run.changed(worktree, base_hash, head_hash)
    source_files = sorted(path for path in changes if profile.is_source(path))
    if exempt or not source_files:
        return {"verdict": "exempt", "reason": exempt or "no changed source file", "source_files": source_files}
    tests = _changed_tests(worktree, base_hash, head_hash, profile)
    base_renames = red_run.renames(worktree, base_hash, head_hash)
    base_paths = {new: old for old, new in base_renames.items()}
    base_files = []
    for path in tests:
        old_path = base_paths.get(path, path)
        if profile.is_runnable(old_path) and red_run.exists(worktree, base_hash, old_path):
            base_files.append(old_path)
    base_report = red_run.run_tests(worktree, base_hash, sorted(set(base_files)), profile)
    old = {(base_renames.get(case.file, case.file), case.name): case.outcome for case in base_report.cases}
    base_load_failures = {base_renames.get(file, file): message
                          for file, message in base_report.load_failures.items()}
    marks, records, unrun = _mark_records(worktree, base_hash, head_hash, profile)
    head_files = [path for path in tests if profile.is_runnable(path) and red_run.exists(worktree, head_hash, path)]
    not_run = sorted(set(unrun) | {path for path in tests
                                   if profile.is_unrun_test(path) and red_run.exists(worktree, head_hash, path)})
    head_report = red_run.run_tests(worktree, head_hash, head_files, profile)
    red = []
    born_green = []
    unproven = []
    failing_before = []
    not_green = []
    for case in sorted(head_report.cases, key=lambda item: (item.file, item.name)):
        if case.outcome == "skipped":
            continue
        key = (case.file, case.name)
        row = {"file": case.file, "name": case.name}
        failed_before = old.get(key) in ("assertion", "thrown")
        if failed_before:
            failing_before.append(row)
        elif _has_red_run(worktree, records, head_hash, key, profile):
            red.append(row)
        else:
            error = _touch_error(records, key)
            if error is not None:
                unproven.append({**row, "error": error})
            elif key in old:
                pass
            elif _last_ran_passed(records, key):
                born_green.append(row)
            else:
                unproven.append({**row, "error": "never ran at a red mark"})
        if case.outcome in ("assertion", "thrown") and not failed_before:
            not_green.append({**row, "error": case.message})
    for file, message in sorted(head_report.load_failures.items()):
        if file in base_load_failures:
            failing_before.append({"file": file})
        else:
            not_green.append({"file": file, "error": message})
    changed_test_lines = _changed_test_lines(worktree, base_hash, head_hash, profile)
    reasons = []
    if not marks:
        reasons.append("no_mark")
    if not red and not not_run:
        reasons.append("no_red")
    if unproven:
        reasons.append("unproven")
    if not_green:
        reasons.append("not_green")
    if reasons:
        verdict = "failed"
    elif red:
        verdict = "proven"
    else:
        verdict = "unchecked"
    return {
        "verdict": verdict,
        "reasons": reasons,
        "marks": marks,
        "red": red,
        "born_green": born_green,
        "unproven": unproven,
        "failing_before": failing_before,
        "not_green": not_green,
        "changed_test_lines": changed_test_lines,
        "not_run": not_run,
        "source_files": source_files,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="red_check.py")
    commands = parser.add_subparsers(dest="command", required=True)
    mark = commands.add_parser("mark")
    mark.add_argument("--worktree", required=True)
    mark.add_argument("--base", required=True)
    mark.add_argument("--profile", required=True)
    task = commands.add_parser("task")
    task.add_argument("--worktree", required=True)
    task.add_argument("--base", required=True)
    task.add_argument("--profile", required=True)
    task.add_argument("--exempt", default="")
    args = parser.parse_args(argv)
    key = "result" if args.command == "mark" else "verdict"
    try:
        profile = red_profile.load(args.profile)
        if args.command == "task":
            output = check_task(args.worktree, args.base, profile, args.exempt)
        else:
            output = check_mark(args.worktree, args.base, profile)
    except Exception as error:
        output = {key: "error", "message": str(error)}
    print(json.dumps(output))
    return EXITS[output[key]]


if __name__ == "__main__":
    sys.exit(main())
