from __future__ import annotations
import os
import pathlib
import signal
import subprocess
import tempfile
from typing import Sequence

import red_profile
import red_report

TIME_LIMIT = 300.0
OUTPUT_LIMIT = 2000


class RunError(Exception):
    pass


def _clean_env() -> dict:
    return {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}


def _git_bytes(worktree: str, *args: str) -> bytes:
    subcommand = args[0] if args else ""
    try:
        done = subprocess.run(["git", "-C", worktree, *args], capture_output=True, env=_clean_env())
    except OSError as error:
        raise RunError(f"git {subcommand} failed: {error}") from error
    if done.returncode != 0:
        stderr = done.stderr.decode("utf-8", "surrogateescape").strip()
        raise RunError(f"git {subcommand} failed: {stderr}")
    return done.stdout


def git(worktree: str, *args: str) -> str:
    return _git_bytes(worktree, *args).decode("utf-8", "surrogateescape")


def changed(worktree: str, old: str, new: str) -> dict:
    text = git(worktree, "diff-tree", "-r", "-z", "--name-status", "--no-renames", old, new)
    parts = text.split("\0")
    result = {}
    index = 0
    while index + 1 < len(parts) and parts[index]:
        result[parts[index + 1]] = parts[index][0]
        index += 2
    return result


def renames(worktree: str, old: str, new: str) -> dict:
    text = git(worktree, "diff-tree", "-r", "-z", "--name-status", "-M", "--diff-filter=R", old, new)
    parts = text.split("\0")
    result = {}
    index = 0
    while index + 2 < len(parts) and parts[index]:
        result[parts[index + 1]] = parts[index + 2]
        index += 3
    return result


def exists(worktree: str, commit: str, path: str) -> bool:
    try:
        _git_bytes(worktree, "cat-file", "-e", f"{commit}:{path}")
    except RunError:
        return False
    return True


def file_lines(worktree: str, commit: str, path: str) -> list:
    if not exists(worktree, commit, path):
        return []
    return _git_bytes(worktree, "show", f"{commit}:{path}").decode("utf-8", "replace").splitlines()


def _untar(archive: str, destination: str) -> None:
    try:
        done = subprocess.run(["tar", "-xf", archive, "-C", destination], capture_output=True)
    except OSError as error:
        raise RunError(f"cannot start tar: {error}") from error
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip()
        raise RunError(f"tar failed: {message}")


def _link_node_modules(worktree: str, commit: str, copy: str) -> None:
    modules = os.path.join(worktree, "node_modules")
    if os.path.isdir(modules) and not exists(worktree, commit, "node_modules"):
        os.symlink(os.path.realpath(modules), os.path.join(copy, "node_modules"))


def _command(items: Sequence[str], files: Sequence[str], report: str) -> list:
    command = []
    for item in items:
        if item == "{files}":
            command.extend(files)
        else:
            command.append(item.replace("{report}", report))
    return command


def _tail(output: bytes) -> str:
    return output.decode("utf-8", "replace").strip()[-OUTPUT_LIMIT:]


def _run(command: Sequence[str], cwd: str, time_limit: float) -> bytes:
    try:
        process = subprocess.Popen(command, cwd=cwd, env=_clean_env(), stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, start_new_session=True)
    except OSError as error:
        name = command[0] if command else ""
        raise RunError(f"cannot start the test runner {name}: {error}") from error
    try:
        output, _ = process.communicate(timeout=time_limit)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except OSError:
            pass
        process.communicate()
        raise RunError(f"the test runner ran past the time limit of {time_limit} seconds") from None
    return output


def run_tests(worktree: str, commit: str, files: Sequence[str], profile: red_profile.Profile,
              time_limit: float = TIME_LIMIT) -> red_report.Report:
    requested = list(files)
    if not requested:
        return red_report.Report([], {})
    with tempfile.TemporaryDirectory() as temp:
        root = os.path.realpath(temp)
        archive = os.path.join(root, "commit.tar")
        copy = os.path.join(root, "copy")
        os.mkdir(copy)
        pathlib.Path(archive).write_bytes(_git_bytes(worktree, "archive", "--format=tar", commit))
        _untar(archive, copy)
        _link_node_modules(worktree, commit, copy)
        report_path = os.path.join(root, "report.json")
        command = _command(profile.command, requested, report_path)
        output = _run(command, copy, time_limit)
        if not os.path.isfile(report_path):
            raise RunError(f"the test runner wrote no report: {_tail(output)}")
        report = red_report.parse(pathlib.Path(report_path).read_text(encoding="utf-8"), copy)
        wanted = set(requested)
        cases = [case for case in report.cases if case.file in wanted]
        load_failures = {path: message for path, message in report.load_failures.items() if path in wanted}
        present = {case.file for case in cases} | set(load_failures)
        missing = [path for path in requested if path not in present]
        if missing:
            raise RunError(f"the test report leaves out: {', '.join(missing)}")
        return red_report.Report(cases, load_failures)
