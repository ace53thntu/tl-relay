from __future__ import annotations
import os
import pathlib
import shutil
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
        status = parts[index][0]
        result[parts[index + 1]] = "M" if status == "T" else status
        index += 2
    return result


def renames(worktree: str, old: str, new: str) -> dict:
    text = git(worktree, "diff-tree", "-r", "-z", "--name-status", "-M", "-l0", "--diff-filter=R", old, new)
    parts = text.split("\0")
    result = {}
    index = 0
    while index + 2 < len(parts) and parts[index]:
        result[parts[index + 1]] = parts[index + 2]
        index += 3
    return result


def _require_commit(worktree: str, commit: str) -> None:
    git(worktree, "rev-parse", "--verify", f"{commit}^{{commit}}")


def exists(worktree: str, commit: str, path: str) -> bool:
    _require_commit(worktree, commit)
    try:
        _git_bytes(worktree, "cat-file", "-e", f"{commit}:{path}")
    except RunError:
        return False
    return True


def file_lines(worktree: str, commit: str, path: str) -> list:
    if not exists(worktree, commit, path):
        return []
    text = _git_bytes(worktree, "show", f"{commit}:{path}").decode("utf-8", "surrogateescape")
    if not text:
        return []
    lines = text.split("\n")
    if lines[-1] == "":
        lines.pop()
    return lines


def _untar(archive: str, destination: str) -> None:
    try:
        done = subprocess.run(["tar", "-xf", archive, "-C", destination], capture_output=True)
    except OSError as error:
        raise RunError(f"cannot start tar: {error}") from error
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip()
        raise RunError(f"tar failed: {message}")


def _inside(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


TEMPORARY_FOLDERS = (".cache", ".vite", ".vite-temp")


def _checkouts(worktree: str, found: dict) -> list:
    rows = git(worktree, "worktree", "list", "--porcelain").split("\n")
    roots = {os.path.realpath(row[len("worktree "):]) for row in rows if row.startswith("worktree ")}
    roots.add(os.path.realpath(worktree))
    for folder, modules in found.items():
        ending = os.sep + os.path.join(folder, "node_modules")
        if modules.endswith(ending):
            roots.add(modules[:-len(ending)])
    return sorted(roots, key=len, reverse=True)


def _commit_path(real: str, stores: Sequence[str], roots: Sequence[str], copy: str) -> str:
    if not any(_inside(real, store) for store in stores):
        for root in roots:
            inner = os.path.relpath(real, root)
            if _inside(real, root) and "node_modules" not in pathlib.PurePath(inner).parts:
                return os.path.join(copy, inner)
    return real


def _link_entries(modules: str, target: str, stores: Sequence[str], roots: Sequence[str], copy: str) -> None:
    os.mkdir(target)
    with os.scandir(modules) as entries:
        for entry in entries:
            if entry.name in TEMPORARY_FOLDERS:
                continue
            link = os.path.join(target, entry.name)
            if (entry.name == ".bin" or entry.name.startswith("@")) and entry.is_dir():
                _link_entries(entry.path, link, stores, roots, copy)
            elif os.path.basename(modules) == ".bin" and entry.is_file(follow_symlinks=False):
                shutil.copy2(entry.path, link)
            else:
                os.symlink(_commit_path(os.path.realpath(entry.path), stores, roots, copy), link)


def _link_node_modules(worktree: str, commit: str, copy: str) -> None:
    files = git(worktree, "ls-tree", "-r", "-z", "--name-only", commit).split("\0")
    folders = {os.path.dirname(path) for path in files if os.path.basename(path) == "package.json"}
    found = {}
    for folder in sorted(folders | {""}):
        modules = os.path.realpath(os.path.join(worktree, folder, "node_modules"))
        target = os.path.join(copy, folder, "node_modules")
        if os.path.isdir(modules) and os.path.isdir(os.path.dirname(target)) and not os.path.lexists(target):
            found[folder] = modules
    roots = _checkouts(worktree, found)
    for folder, modules in found.items():
        _link_entries(modules, os.path.join(copy, folder, "node_modules"), list(found.values()), roots, copy)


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


def _kill_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _run(command: Sequence[str], cwd: str, time_limit: float, output_path: str) -> bytes:
    with open(output_path, "wb") as output:
        try:
            process = subprocess.Popen(command, cwd=cwd, env=_clean_env(), stdin=subprocess.DEVNULL,
                                       stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
        except OSError as error:
            name = command[0] if command else ""
            raise RunError(f"cannot start the test runner {name}: {error}") from error
        try:
            process.wait(timeout=time_limit)
        except subprocess.TimeoutExpired:
            raise RunError(f"the test runner ran past the time limit of {time_limit} seconds") from None
        finally:
            _kill_group(process)
    return pathlib.Path(output_path).read_bytes()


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
        output_path = os.path.join(root, "output.txt")
        report_path = os.path.join(root, "report.json")
        command = _command(profile.command, requested, report_path)
        output = _run(command, copy, time_limit, output_path)
        if not os.path.isfile(report_path):
            raise RunError(f"the test runner wrote no report: {_tail(output)}")
        text = pathlib.Path(report_path).read_bytes().decode("utf-8", "replace")
        report = red_report.parse(text, copy)
        wanted = set(requested)
        cases = [case for case in report.cases if case.file in wanted]
        load_failures = {path: message for path, message in report.load_failures.items() if path in wanted}
        present = {case.file for case in cases} | set(load_failures)
        missing = [path for path in requested if path not in present]
        if missing:
            raise RunError(f"the test report leaves out: {', '.join(missing)}")
        return red_report.Report(cases, load_failures)
