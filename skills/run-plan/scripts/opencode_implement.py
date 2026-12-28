#!/usr/bin/env python3
from __future__ import annotations
import argparse
import html
import json
import os
import pathlib
import re
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from typing import Iterator, Mapping, Sequence

SCRIPT_DIR = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
import secret_guard

SECRET_PATTERNS = ("**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/.npmrc",
                   ".env", ".env.*", "*.pem", "*.key", ".npmrc")
DENIED_BASH = ("curl *", "wget *", "ssh *", "scp *", "nc *", "git push*", "gh *", "env*", "printenv*",
               "cat *.env*", "source *.env*")
GLOB_CHARS = "*?[]{}"
REPO_GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")
ENV_KEEP = ("PATH", "HOME", "TMPDIR")
ENV_FLAGS = {
    "OPENCODE_DISABLE_PROJECT_CONFIG": "1",
    "OPENCODE_DISABLE_FREE_MODELS": "1",
    "OPENCODE_DISABLE_CLAUDE_CODE": "1",
    "OPENCODE_DISABLE_AUTOUPDATE": "1",
    "OPENCODE_DISABLE_MODELS_FETCH": "1",
}
TERM_WAIT = 5.0
KILL_WAIT = 2.0
DELETE_WAIT = 60.0
EXPORT_WAIT = 60.0


def parse_model(spec: str) -> tuple[str, str, str]:
    if spec.count("#") != 1 or any(ch.isspace() for ch in spec):
        raise ValueError(f"model must look like provider/model#variant, got {spec!r}")
    head, hash_sep, variant = spec.partition("#")
    provider, slash_sep, model = head.partition("/")
    if not (hash_sep and slash_sep and provider and model and variant):
        raise ValueError(f"model must look like provider/model#variant, got {spec!r}")
    return provider, model, variant


def _forms(path: pathlib.Path) -> list[str]:
    return list(dict.fromkeys((os.path.abspath(path), os.path.realpath(path))))


def _check_path(path: pathlib.Path) -> None:
    if not path.is_absolute():
        raise ValueError(f"path must be absolute, got {str(path)!r}")
    for text in (str(path), *_forms(path)):
        if any(ch in text for ch in GLOB_CHARS):
            raise ValueError(f"path must be free of {GLOB_CHARS!r}, got {text!r}")


def build_config(spec: str, brief: pathlib.Path, report: pathlib.Path) -> dict:
    """Inside the run directory, the read rules allow only the brief and the report, and the edit rules allow only the report. No live check has confirmed the glob and grep denies."""
    provider, model, _ = parse_model(spec)
    _check_path(brief)
    _check_path(report)
    dir_forms = list(dict.fromkeys(f for p in (brief, report) for f in _forms(p.parent)))
    secrets = {pattern: "deny" for pattern in SECRET_PATTERNS}
    run_dir_denies = {f"{form}/*": "deny" for form in dir_forms}

    def only(*allowed: pathlib.Path) -> dict:
        return {**secrets, **run_dir_denies, **{form: "allow" for p in allowed for form in _forms(p)}}

    return {
        "$schema": "https://opencode.ai/config.json",
        "model": spec,
        "small_model": f"{provider}/{model}",
        "enabled_providers": [provider],
        "share": "disabled",
        "websearch": False,
        "shell": "/bin/bash",
        "permission": {
            "read": only(brief, report),
            "edit": only(report),
            "glob": {**secrets, **run_dir_denies},
            "grep": {**secrets, **run_dir_denies},
            "webfetch": "deny",
            "task": "deny",
            "skill": "deny",
            "question": "deny",
            "external_directory": {"*": "deny", **{f"{form}/*": "allow" for form in dir_forms}},
            "bash": {"*": "allow", **{cmd: "deny" for cmd in DENIED_BASH}},
        },
    }


def build_env(base: Mapping[str, str], config_dir: pathlib.Path) -> dict[str, str]:
    env = {key: base[key] for key in ENV_KEEP if key in base}
    env["OPENCODE_CONFIG_DIR"] = str(config_dir)
    env.update(ENV_FLAGS)
    return env


def repo_name(worktree: pathlib.Path) -> str:
    env = {key: value for key, value in os.environ.items() if key not in REPO_GIT_VARS}
    result = subprocess.run(["git", "-C", str(worktree), "config", "--get-all", "remote.origin.url"],
                            capture_output=True, text=True, env=env)
    values = [line.strip() for line in result.stdout.splitlines()]
    last_reset = max((i for i, value in enumerate(values) if not value), default=-1)
    url = next(iter(values[last_reset + 1:]), "")
    if result.returncode != 0 or not url:
        raise ValueError(f"no origin remote in {worktree}")
    name = re.split(r"[/:]", url.rstrip("/"))[-1].removesuffix(".git")
    if not name:
        raise ValueError(f"cannot read a repo name from {url!r}")
    return name


def repo_allowed(name: str, allowed: Sequence[str], affects: Sequence[str]) -> bool:
    return name in allowed and name in affects


STATUS_TOKENS = ("DONE", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT")


def render_prompt(template: str, task: str, brief: pathlib.Path, report: pathlib.Path,
                  worktree: pathlib.Path, context: str) -> str:
    for key, value in (("[TASK]", task), ("[BRIEF_FILE]", str(brief)), ("[REPORT_FILE]", str(report)),
                       ("[DIRECTORY]", str(worktree)), ("[CONTEXT]", context.strip() or "None for this task.")):
        template = template.replace(key, value)
    return template


def _event(line: str) -> dict | None:
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def session_id_from(line: str) -> str | None:
    event = _event(line)
    session = event.get("sessionID") if event else None
    return session if isinstance(session, str) and session else None


def final_text(stdout: str) -> str:
    texts = []
    for line in stdout.splitlines():
        event = _event(line)
        if event and event.get("type") == "text" and isinstance(event.get("part"), dict):
            texts.append(str(event["part"].get("text", "")))
    for index in range(len(texts) - 1, -1, -1):
        if _status_lines(texts[index]):
            return "\n".join(texts[index:])
    return next((t for t in reversed(texts) if t.strip()), "")


_TOKEN_ALT = "|".join(sorted(STATUS_TOKENS, key=len, reverse=True))
_STATUS_LINE = re.compile(r"\s*(?:[-*]\s+)?`?\*\*Status:\*\*\s*`?(" + _TOKEN_ALT + r")(?![A-Za-z0-9])(.*)")
_STATUS_HEADER = re.compile(r"[\s>]*(?:(?:[-*+•∗⁎✱٭⋆]|\d{1,9}[.)])\s[\s>]*)?(?:#{1,6}\s+)?`?[*_∗⁎✱٭⋆]*(?i:status)\s*(?:[*_∗⁎✱٭⋆]+\s*)?[:∶]\s*(?:[*_∗⁎✱٭⋆]+\s*)?(?:[`~\"'“‘„‚«‹»”’›〝‟‛「『【《〈〔〖〘〚⦅(\[{]+[*_∗⁎✱٭⋆]{0,3})?(?i:" + _TOKEN_ALT + r")(?![A-Za-z0-9]).*")
_UPPERCASE_JOINER = r"(?:(?<![*_])[*_]{0,3}[,;:/—–.(?!…\[。、「『【《〈〔〖〘〚⦅{\"'“‘„‚«‹»”’›〝‟‛\\~|-][*_]{0,3})"
_ANYCASE_JOINER = r"(?:(?<![*_])[*_]{0,3}(?:->|=>|[&+→⇒]|(?i:and|or|but)(?![A-Za-z0-9])|或者|但是|并且|並且|および|または|及び|又は|和|与|與|以及|及|或|但)[*_]{0,3})"
_AMBIGUOUS_TAIL = re.compile(r"[A-Za-z0-9\u0300-\u034e\u0350-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]|[`*]*_|[`\"'”’“‘«»‹›*\u200b]*[^\W_A-Za-z0-9]|`?(?:\s*(?:[-‐]+\w|[-‐–—]+[\s.,;:!?)\]…`*\"'”’。、」』】》〉〕]*$)|[–—][A-Z]{2,}[-‐_–—])|[`\s]*(?:(?:(?:" + _ANYCASE_JOINER + "|" + _UPPERCASE_JOINER + r")\s*)*(?:(?<![*_])(?P<e1>[*_])(?:(?P<e2>[*_])(?P<e3>[*_])?)?[|/](?(e3)(?P=e3))(?(e2)(?P=e2))(?P=e1)|[|/])|(?:[*_~]+[`\"'“‘„‚«‹»”’›〝‟‛]?|(?<=`))(?:" + _TOKEN_ALT + r")(?![A-Za-z0-9]|[-‐_][A-Za-z0-9])|(?:(?:" + _ANYCASE_JOINER + "|" + _UPPERCASE_JOINER + r")\s*)*(?:(?:" + _ANYCASE_JOINER + "|" + _UPPERCASE_JOINER + r")\s*[`*_]*(?:" + _TOKEN_ALT + r")(?![A-Za-z0-9])|(?:" + _ANYCASE_JOINER + r"\s*[`*_\"'“‘„‚«‹»”’›〝‟‛「『]*|(?:(?<![*_])[*_]{1,3})?[\"'“‘„‚«‹»”’›〝‟‛「『][*_]{0,3})(?i:" + _TOKEN_ALT + r")(?![A-Za-z0-9]|[-_][A-Za-z0-9]|-_|_+[A-Za-z0-9]))`?)")
_BLANKS = "\u115f\u1160\u2800\u3164\uffa0"
_IGNORABLE = "".join(map(chr, (0x34F, 0x17B4, 0x17B5, 0x180B, 0x180C, 0x180D, 0x180F, *range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0))))
_MARKDOWN_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
_LONG_DECIMAL_REFERENCE = re.compile(r"&#[0-9]{8,}")
_ASTERISK_LOOKALIKES = str.maketrans("∗⁎✱٭⋆", "*****")
_ZERO_PADDED_REFERENCE = re.compile(r"&#0+(?=[0-9])")
_SECOND_HEADER = re.compile(r"(?<![A-Za-z0-9])(?i:status)\s*(?:[*_∗⁎✱٭⋆]+\s*)?[:∶]\s*(?:[*_∗⁎✱٭⋆]+\s*)?(?:[`~\"'“‘„‚«‹»”’›〝‟‛「『【《〈〔〖〘〚⦅(\[{]+[*_∗⁎✱٭⋆]{0,3})?(?i:" + _TOKEN_ALT + r")(?![A-Za-z0-9])")
_FENCE = re.compile(r"(`{3,}|~{3,})(.*)")
_OTHER_BREAK = re.compile(r"[\v\f\x1c-\x1e\x85\u2028\u2029]")
_LIST_ITEM = re.compile(r"[-*+] ")


def _status_lines(text: str) -> list:
    headers, fenced, held, fence, indent, sure = [], set(), [], "", "", not _OTHER_BREAK.search(text)
    for line in text.splitlines():
        if not fence:
            indent = "  " if _LIST_ITEM.match(line) else ""
        elif line.strip(" \t") and not line.startswith(indent):
            sure = False
        mark = _FENCE.fullmatch(line[len(indent):])
        if fence and mark and mark.group(1).startswith(fence) and not mark.group(2).strip(" \t"):
            fenced.update(held)
            held, fence = [], ""
        elif not fence and mark and not (mark.group(1)[0] == "`" and "`" in mark.group(2)):
            fence = mark.group(1)
        else:
            if "```" in line or "~~~" in line or not fence and line.lstrip(" ").startswith("<"):
                sure = False
            if any(_STATUS_HEADER.fullmatch(form) for form in _header_forms(line)):
                if fence:
                    held.append(len(headers))
                headers.append(line)
    if sure and headers and not _STATUS_LINE.fullmatch(headers[-1]):
        return [line for index, line in enumerate(headers) if index not in fenced] or headers
    return headers


def _fold_tail(tail: str) -> str:
    if tail.isascii():
        return tail
    folds = {}
    for char in set(tail):
        folded = unicodedata.normalize("NFKC", char)
        if len(folded) == 1 and folded != char and not char.isalnum() and not folded.isalnum() and folded not in "-_":
            folds[ord(char)] = folded
    return tail.translate(folds)


def _nfkc(text: str) -> str:
    if text.isascii():
        return text
    return text.translate({ord(char): unicodedata.normalize("NFKC", char) for char in set(text)})


def _strip_format(text: str) -> str:
    if text.isascii():
        return text
    return text.translate({ord(char): None for char in set(text) if unicodedata.category(char) == "Cf"})


def _invisible(char: str) -> str | None:
    if char in _BLANKS:
        return " "
    if char in _IGNORABLE or (unicodedata.category(char) == "Cc" and not char.isspace()):
        return None
    return char


def _strip_invisible(text: str) -> str:
    if text.isascii() and text.isprintable():
        return text
    return text.translate({ord(char): _invisible(char) for char in set(text)})


def _folds(text: str) -> Iterator[str]:
    folded = _fold_tail(text)
    yield folded
    stripped = _strip_format(folded)
    if stripped != folded:
        yield stripped
    cleaned = _strip_invisible(stripped)
    if cleaned != stripped:
        yield cleaned
    normal = _nfkc(text)
    if normal != folded:
        yield normal
        stripped_normal = _strip_format(normal)
        if stripped_normal != normal:
            yield stripped_normal
        cleaned_normal = _strip_invisible(stripped_normal)
        if cleaned_normal != stripped_normal:
            yield cleaned_normal


def _variants(text: str) -> Iterator[str]:
    yield from _folds(text)
    unescaped = _MARKDOWN_ESCAPE.sub(r"\1", text)
    if unescaped != text:
        yield from _folds(unescaped)
    decoded = html.unescape(_LONG_DECIMAL_REFERENCE.sub("&#65533", text))
    if decoded != text:
        yield from _folds(decoded)


def _header_forms(line: str) -> Iterator[str]:
    for text in dict.fromkeys((line, _ZERO_PADDED_REFERENCE.sub("&#", line))):
        yield from _variants(text)


def _tail_forms(tail: str) -> Iterator[str]:
    seen = set()
    for text in dict.fromkeys((tail, tail.translate(_ASTERISK_LOOKALIKES), _ZERO_PADDED_REFERENCE.sub("&#", tail))):
        for form in _variants(text):
            for each in (form, form.translate(_ASTERISK_LOOKALIKES)):
                if each not in seen:
                    seen.add(each)
                    yield each


def reply_status(text: str) -> str | None:
    lines = _status_lines(text)
    match = _STATUS_LINE.fullmatch(lines[-1]) if lines else None
    if not match:
        return None
    if any(_AMBIGUOUS_TAIL.match(form) or _SECOND_HEADER.search(form) for form in _tail_forms(match.group(2))):
        return None
    return match.group(1)


def model_mismatches(export: dict, spec: str) -> list[str]:
    provider, model, variant = parse_model(spec)
    expected = {"providerID": provider, "id": model, "variant": variant}
    raw = export.get("messages")
    messages = [m for m in raw if isinstance(m, dict) and m.get("type") == "assistant"] if isinstance(raw, list) else []
    if not messages:
        return ["no assistant message"]
    lines = []
    for index, message in enumerate(messages):
        actual = message.get("model") if isinstance(message.get("model"), dict) else {}
        if any(actual.get(field) != want for field, want in expected.items()):
            found = f"{actual.get('providerID')}/{actual.get('id')}#{actual.get('variant')}"
            lines.append(f"assistant message {index}: model is {found}, expected {spec}")
    return lines


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="opencode_implement")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    for flag in ("--run-dir", "--worktree", "--task", "--brief", "--report", "--model"):
        run.add_argument(flag, required=True)
    run.add_argument("--allow-repo", action="append", default=[])
    run.add_argument("--affects", action="append", default=[])
    run.add_argument("--context-file")
    run.add_argument("--session")
    run.add_argument("--message-file")
    for name in ("list", "cleanup"):
        mode = sub.add_parser(name)
        mode.add_argument("--run-dir", required=True)
        mode.add_argument("--task")
    status = sub.add_parser("status")
    status.add_argument("--report", required=True)
    return parser.parse_args(argv)


def _record_session(progress: pathlib.Path, session: str, task: str) -> None:
    line = f"OpenCode session: {session} (task {task})"
    existing = progress.read_text() if progress.exists() else ""
    if line not in existing.splitlines():
        _append_line(progress, existing, line)


def _record_pid(progress: pathlib.Path, pid: int, task: str) -> None:
    existing = progress.read_text() if progress.exists() else ""
    _append_line(progress, existing, f"OpenCode pid: {pid} (task {task})")


def _append_line(progress: pathlib.Path, existing: str, line: str) -> None:
    with progress.open("a") as handle:
        handle.write(("\n" if existing and not existing.endswith("\n") else "") + line + "\n")


def _record_pid_ended(progress: pathlib.Path, pid: int) -> None:
    try:
        existing = progress.read_text() if progress.exists() else ""
        _append_line(progress, existing, f"OpenCode pid ended: {pid}")
    except OSError as exc:
        print(f"cannot write the ledger for pid {pid}: {exc}", file=sys.stderr)


def recorded_sessions(ledger: pathlib.Path, task: str | None = None) -> list[str]:
    if not ledger.exists():
        return []
    lines = ledger.read_text().splitlines()
    deleted = {m.group(1) for line in lines if (m := re.fullmatch(r"OpenCode session deleted: (\S+)", line))}
    found: list[str] = []
    for line in lines:
        match = re.fullmatch(r"OpenCode session: (\S+) \(task (\S+)\)", line)
        if match and (task is None or match.group(2) == task) and match.group(1) not in deleted \
                and match.group(1) not in found:
            found.append(match.group(1))
    return found


def recorded_pids(ledger: pathlib.Path, task: str | None = None) -> list[int]:
    if not ledger.exists():
        return []
    last_start: dict[int, int] = {}
    last_ended: dict[int, int] = {}
    last_task: dict[int, str] = {}
    order: list[int] = []
    for index, line in enumerate(ledger.read_text().splitlines()):
        started = re.fullmatch(r"OpenCode pid: (\d+) \(task (\S+)\)", line)
        if started:
            pid = int(started.group(1))
            last_task[pid] = started.group(2)
            last_start[pid] = index
            if pid not in order:
                order.append(pid)
            continue
        ended = re.fullmatch(r"OpenCode pid ended: (\d+)", line)
        if ended:
            last_ended[int(ended.group(1))] = index
    return [pid for pid in order if last_start[pid] > last_ended.get(pid, -1)
            and (task is None or last_task[pid] == task)]


def recorded_pid_tasks(ledger: pathlib.Path) -> dict[int, str]:
    if not ledger.exists():
        return {}
    tasks: dict[int, str] = {}
    for line in ledger.read_text().splitlines():
        started = re.fullmatch(r"OpenCode pid: (\d+) \(task (\S+)\)", line)
        if started:
            tasks[int(started.group(1))] = started.group(2)
    return tasks


def is_opencode_run(command: str) -> bool:
    tokens = command.split()
    return any(token.rsplit("/", 1)[-1] == "opencode" and i + 1 < len(tokens) and tokens[i + 1] == "run"
               for i, token in enumerate(tokens))


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _pid_command(pid: int) -> str | None:
    try:
        result = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                                capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def _ps_parents() -> dict[int, int] | None:
    try:
        result = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True)
    except OSError:
        return None
    if result.returncode != 0:
        return None
    parents: dict[int, int] = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) == 2 and all(field.isdigit() for field in fields):
            child, parent = (int(field) for field in fields)
            parents[child] = parent
    return parents


def _ancestors(pid: int, parents: dict[int, int]) -> set[int]:
    ancestors: set[int] = set()
    current = parents.get(pid)
    while current is not None and current not in ancestors:
        ancestors.add(current)
        current = parents.get(current)
    ancestors.discard(pid)
    return ancestors


def is_caller_ancestor(pid: int) -> bool:
    parents = _ps_parents()
    if parents is None:
        return False
    return pid in _ancestors(os.getpid(), parents)


def descendant_pids(pid: int) -> list[int]:
    parents = _ps_parents()
    if parents is None:
        return []
    children: dict[int, list[int]] = {}
    for child, parent in parents.items():
        children.setdefault(parent, []).append(child)
    caller = os.getpid()
    ancestors = _ancestors(caller, parents)
    found: list[int] = []
    queue, seen = [pid], {pid, caller}
    while queue:
        for child in children.get(queue.pop(0), []):
            if child not in seen:
                seen.add(child)
                if child not in ancestors:
                    found.append(child)
                queue.append(child)
    return found


def kill_descendants(pids: list[int]) -> None:
    for child in pids:
        try:
            os.kill(child, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass


def _kill_tree(proc: subprocess.Popen) -> None:
    descendants: list[int] = []
    try:
        if proc.returncode is None:
            descendants = descendant_pids(proc.pid)
    finally:
        proc.kill()
    kill_descendants(descendants)


def _run_bounded(cmd: list[str], cwd: pathlib.Path, env: dict[str, str],
                 wait: float) -> subprocess.CompletedProcess:
    with subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          text=True, errors="replace") as proc:
        try:
            stdout, stderr = proc.communicate(timeout=wait)
        except BaseException:
            _kill_tree(proc)
            raise
    return subprocess.CompletedProcess(cmd, proc.returncode, stdout, stderr)


def _wait_gone(pid: int, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while True:
        if not _alive(pid):
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.1)


def stop_pid(pid: int) -> bool:
    if not _alive(pid):
        return True
    command = _pid_command(pid)
    if command is None:
        if not _alive(pid):
            return True
        print(f"cannot read the command of pid {pid}", file=sys.stderr)
        return False
    if not is_opencode_run(command):
        return True
    if is_caller_ancestor(pid):
        print(f"cannot stop pid {pid}: it is an ancestor of this process", file=sys.stderr)
        return False
    descendants = descendant_pids(pid)
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        kill_descendants(descendants)
        return True
    except PermissionError:
        print(f"cannot stop pid {pid}", file=sys.stderr)
        return False
    kill_descendants(descendants)
    if _wait_gone(pid, TERM_WAIT):
        return True
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    except PermissionError:
        print(f"cannot stop pid {pid}", file=sys.stderr)
        return False
    if _wait_gone(pid, KILL_WAIT):
        return True
    print(f"cannot stop pid {pid}", file=sys.stderr)
    return False


def _list_or_cleanup(args: argparse.Namespace) -> int:
    run_dir = pathlib.Path(args.run_dir)
    if not run_dir.is_absolute():
        print(f"--run-dir must be absolute, got {args.run_dir!r}", file=sys.stderr)
        return 2
    if not run_dir.is_dir():
        print(f"--run-dir does not exist: {args.run_dir!r}", file=sys.stderr)
        return 2
    progress = run_dir / "progress.md"
    sessions = recorded_sessions(progress, args.task)
    if args.command == "list":
        for session in sessions:
            print(session)
        return 0
    env = build_env(os.environ, run_dir / "opencode" / "config")
    failed = False
    unstopped = False
    pid_tasks = recorded_pid_tasks(progress)
    held_tasks: set[str] = set()
    for pid in recorded_pids(progress, args.task):
        if not stop_pid(pid):
            unstopped = True
            if pid in pid_tasks:
                held_tasks.add(pid_tasks[pid])
            continue
        try:
            _append_line(progress, progress.read_text(), f"OpenCode pid ended: {pid}")
        except OSError as exc:
            failed = True
            print(f"cannot write the ledger for pid {pid}: {exc}", file=sys.stderr)
    held_session_tasks: dict[str, str] = {}
    for task in held_tasks:
        for session in recorded_sessions(progress, task):
            held_session_tasks[session] = task
    for session in sessions:
        if session in held_session_tasks:
            print(f"kept {session}: task {held_session_tasks[session]} still has a running pid", file=sys.stderr)
            continue
        try:
            result = _run_bounded(["opencode", "session", "delete", session, "--standalone"],
                                  run_dir, env, DELETE_WAIT)
        except subprocess.TimeoutExpired:
            failed = True
            print(f"cannot delete {session}: timed out after {DELETE_WAIT:g}s", file=sys.stderr)
            continue
        except OSError as exc:
            failed = True
            print(f"cannot delete {session}: {exc}", file=sys.stderr)
            continue
        if result.returncode != 0 and f"Session not found: {session}" not in result.stdout + result.stderr:
            failed = True
            print(f"cannot delete {session}: {result.stderr.strip()}", file=sys.stderr)
            continue
        try:
            _append_line(progress, progress.read_text(), f"OpenCode session deleted: {session}")
        except OSError as exc:
            failed = True
            print(f"cannot write the ledger for {session}: {exc}", file=sys.stderr)
    return 7 if unstopped else 4 if failed else 0


def _error_events(stdout: str) -> list[str]:
    return [line for line in stdout.splitlines() if "error" in str((_event(line) or {}).get("type", ""))]


def _print_error_events(stdout: str) -> None:
    events = _error_events(stdout)
    if events:
        print("\n".join(events), file=sys.stderr)


class TrackedSecrets(Exception):
    pass


class ClosedNpmrc(Exception):
    pass


def _is_closed_npmrc(path: str) -> bool:
    if os.path.basename(path).casefold() != ".npmrc":
        return False
    try:
        with open(path, "rb"):
            return False
    except PermissionError:
        return True
    except OSError:
        return False


def guard_profile(worktree: str) -> str | None:
    if not secret_guard.supported():
        if sys.platform == "darwin":
            raise secret_guard.GuardError("sandbox-exec is not available")
        print("secret guard: not available on this platform", file=sys.stderr)
        return None
    home = os.path.expanduser("~")
    if not os.path.isabs(home):
        raise secret_guard.GuardError("home directory is not known")
    tl_home = os.environ.get("TL_RELAY_HOME") or os.path.join(home, ".tl-relay")
    settings = secret_guard.load_settings(tl_home)
    secret_guard.self_check(home, tl_home)
    tracked = secret_guard.blocking_files(worktree, home, settings)
    if tracked:
        names = [os.path.relpath(path, worktree) for path in tracked]
        if all(_is_closed_npmrc(path) for path in tracked):
            raise ClosedNpmrc(names)
        raise TrackedSecrets(names)
    return secret_guard.build_profile(home, readable=secret_guard.readable_files([worktree], home, settings),
                                      temp=secret_guard.temp_roots(os.environ),
                                      settings_path=os.path.join(tl_home, secret_guard.SETTINGS_FILE))


def _run_opencode(args: argparse.Namespace, env: dict[str, str], message: str,
                  progress: pathlib.Path, profile: str | None = None) -> tuple[int | None, str | None, str, str]:
    cmd = ["opencode", "run", "--standalone", "--auto", "--format", "json", "-m", args.model]
    if args.session:
        cmd += ["--session", args.session]
    cmd.append(message)
    if profile is not None:
        cmd = secret_guard.wrap(cmd, profile)
        env = {**env, "npm_config_userconfig": "/dev/null"}
    lines: list[str] = []
    session = None
    with tempfile.TemporaryFile("w+", errors="replace") as err:
        try:
            proc = subprocess.Popen(cmd, cwd=args.worktree, env=env, stdout=subprocess.PIPE, stderr=err, text=True)
        except OSError as exc:
            return None, None, "", f"cannot run opencode: {exc}"
        with proc:
            try:
                _record_pid(progress, proc.pid, args.task)
            except OSError as exc:
                _kill_tree(proc)
                proc.wait()
                return None, None, "", f"cannot record the pid: {exc}"
            try:
                for line in proc.stdout:
                    lines.append(line)
                    if session is None:
                        session = session_id_from(line)
                        if session:
                            _record_session(progress, session, args.task)
            except OSError as exc:
                _kill_tree(proc)
                proc.wait()
                _record_pid_ended(progress, proc.pid)
                return None, session, "".join(lines), f"cannot record the session: {exc}"
            except UnicodeDecodeError as exc:
                _kill_tree(proc)
                proc.wait()
                _record_pid_ended(progress, proc.pid)
                return None, session, "".join(lines), f"cannot read the opencode output: {exc}"
            code = proc.wait()
            _record_pid_ended(progress, proc.pid)
        err.seek(0)
        return code, session, "".join(lines), err.read()


def step_usage(stdout: str) -> dict[str, int]:
    totals = {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0}
    found = False
    for line in stdout.splitlines():
        event = _event(line)
        if not event or event.get("type") != "step_finish":
            continue
        tokens = event["part"]["tokens"]
        found = True
        totals["input"] += tokens["input"]
        totals["cache_write"] += tokens["cache"]["write"]
        totals["cache_read"] += tokens["cache"]["read"]
        totals["output"] += tokens["output"] + tokens["reasoning"]
    if not found:
        raise ValueError("no step_finish event")
    return totals


def _append_usage(run_dir: pathlib.Path, run: dict, stdout: str) -> None:
    try:
        usage = step_usage(stdout)
        path = run_dir / "opencode" / "usage.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as handle:
            handle.write(json.dumps({**run, **usage}) + "\n")
    except (OSError, LookupError, TypeError, ValueError):
        pass


def _status(args: argparse.Namespace) -> int:
    path = pathlib.Path(args.report)
    if not path.is_absolute():
        print(f"--report must be absolute, got {args.report!r}", file=sys.stderr)
        return 2
    try:
        text = path.read_text(encoding="utf-8")
    except (FileNotFoundError, NotADirectoryError):
        print(f"--report does not exist: {args.report!r}", file=sys.stderr)
        return 2
    except IsADirectoryError:
        print(f"--report is a directory: {args.report!r}", file=sys.stderr)
        return 2
    except (OSError, UnicodeDecodeError) as exc:
        print(f"cannot read --report {args.report!r}: {exc}", file=sys.stderr)
        return 6
    token = reply_status(text)
    if token is None:
        return 1
    print(token)
    return 0


def main(argv: list[str]) -> int:
    try:
        args = _parse_args(argv)
    except SystemExit:
        return 2
    if args.command == "status":
        return _status(args)
    if args.task is not None and (not args.task or any(ch.isspace() for ch in args.task)):
        print(f"--task must be non-empty and contain no whitespace, got {args.task!r}", file=sys.stderr)
        return 2
    if args.command != "run":
        return _list_or_cleanup(args)
    if bool(args.session) != bool(args.message_file):
        print("--session and --message-file go together", file=sys.stderr)
        return 2
    try:
        parse_model(args.model)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    worktree = pathlib.Path(args.worktree)
    for flag, value in (("--worktree", args.worktree), ("--run-dir", args.run_dir)):
        if not pathlib.Path(value).is_absolute():
            print(f"{flag} must be absolute, got {value!r}", file=sys.stderr)
            return 2
    try:
        allowed = repo_allowed(repo_name(worktree), args.allow_repo, args.affects)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 5
    if not allowed:
        print("repo is not in the allowlist and the affected repos", file=sys.stderr)
        return 5
    try:
        profile = guard_profile(args.worktree)
    except TrackedSecrets as exc:
        print("\n".join(f"tracked protected file: {path}" for path in exc.args[0]), file=sys.stderr)
        return 8
    except ClosedNpmrc as exc:
        print("\n".join(f"cannot read {path}: the secret guard keeps it closed" for path in exc.args[0]),
              file=sys.stderr)
        print("Put the worktree path in the Bash command, as in: W=<worktree> bash <script>\n"
              "If the path is already there, .npmrc may hold a credential.", file=sys.stderr)
        return 10
    except secret_guard.GuardError as exc:
        print(f"secret guard: {exc}", file=sys.stderr)
        return 9
    run_dir = pathlib.Path(args.run_dir)
    try:
        config = build_config(args.model, pathlib.Path(args.brief), pathlib.Path(args.report))
        if args.session:
            message = "Message from the run-plan controller:\n\n" + pathlib.Path(args.message_file).read_text()
        else:
            context = pathlib.Path(args.context_file).read_text() if args.context_file else ""
            template = (SCRIPT_DIR.parent / "opencode-prompt.md").read_text()
            message = render_prompt(template, args.task, pathlib.Path(args.brief),
                                    pathlib.Path(args.report), worktree, context)
    except (ValueError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 2
    config_dir = run_dir / "opencode" / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "opencode.json").write_text(json.dumps(config, indent=2))
    env = build_env(os.environ, config_dir)

    start = time.time()
    code, session, stdout, stderr = _run_opencode(args, env, message, run_dir / "progress.md", profile)
    end = time.time()
    if code is not None or stdout:
        _append_usage(run_dir, {"task": args.task, "session": session, "model": args.model,
                                "start": start, "end": end, "exit": code}, stdout)
    if code != 0 or not session:
        if code == 0:
            print("opencode printed no session id", file=sys.stderr)
        elif code is not None:
            if _error_events(stdout) or stderr.strip():
                print(f"opencode exited {code}", file=sys.stderr)
            else:
                print(f"opencode exited {code} and printed no error", file=sys.stderr)
        if stderr.strip():
            print(stderr.lstrip("\n").rstrip(), file=sys.stderr)
        _print_error_events(stdout)
        return 4
    try:
        export = _run_bounded(["opencode", "session", "export", session, "--standalone"],
                              worktree, env, EXPORT_WAIT)
    except subprocess.TimeoutExpired:
        print(f"model check could not run: export timed out after {EXPORT_WAIT:g}s")
        return 3
    except OSError as exc:
        print(f"model check could not run: {exc}")
        return 3
    if export.returncode != 0:
        print(f"model check could not run: {export.stderr.strip()}")
        return 3
    try:
        data = json.loads(export.stdout)
        if not isinstance(data, dict):
            raise ValueError("export is not a JSON object")
    except ValueError as exc:
        print(f"model check failed: cannot read the session export: {exc}")
        return 3
    mismatches = model_mismatches(data, args.model)
    if mismatches:
        print("\n".join(mismatches))
        return 3
    count = sum(1 for m in data["messages"] if isinstance(m, dict) and m.get("type") == "assistant")
    print(f"model check: {count} assistant messages")
    reply = final_text(stdout)
    if reply_status(reply) is None:
        if reply.strip():
            print(reply, file=sys.stderr)
        print("opencode reply has no unambiguous **Status:** line", file=sys.stderr)
        if stderr.strip():
            print(stderr.lstrip("\n").rstrip(), file=sys.stderr)
        _print_error_events(stdout)
        return 4
    print(reply)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
