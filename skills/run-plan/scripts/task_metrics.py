#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import sys
from datetime import datetime
from typing import Sequence

BRIEF_PATTERN = re.compile(r"task-([A-Za-z0-9.]+)-brief\.md")
REVIEW_PATTERN = re.compile(r"review-[\w.*<>-]*\.diff")
SYNTHETIC_MODEL = "<synthetic>"
BUCKETS = (
    ("input", "input_tokens"),
    ("cache_write", "cache_creation_input_tokens"),
    ("cache_read", "cache_read_input_tokens"),
    ("output", "output_tokens"),
)


def _parse_line(raw: bytes):
    try:
        entry = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    return entry if isinstance(entry, dict) else None


def _first_user_entry(path: pathlib.Path):
    with path.open("rb") as handle:
        for raw in handle:
            entry = _parse_line(raw)
            if entry is not None and entry.get("type") == "user":
                return entry
    return None


def _parse_lines(path: pathlib.Path) -> list:
    lines = []
    with path.open("rb") as handle:
        for raw in handle:
            entry = _parse_line(raw)
            if entry is not None:
                lines.append(entry)
    return lines


def _content_text(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str):
            parts.append(block["text"])
    return "".join(parts)


def _entry_text(entry) -> str:
    if not isinstance(entry, dict):
        return ""
    message = entry.get("message")
    if not isinstance(message, dict):
        return ""
    return _content_text(message.get("content"))


def _timestamp(entry: dict):
    value = entry.get("timestamp")
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _is_stretch_start(entry: dict) -> bool:
    if entry.get("type") != "user":
        return False
    message = entry.get("message")
    if not isinstance(message, dict):
        return False
    content = message.get("content")
    if not isinstance(content, list):
        return True
    for block in content:
        if isinstance(block, dict) and block.get("type") == "tool_result":
            return False
    return True


def _stretches(lines: list) -> list:
    stretches = []
    start = None
    end = None
    for entry in lines:
        moment = _timestamp(entry)
        if _is_stretch_start(entry):
            if start is not None:
                stretches.append((start, end if end is not None else start))
            start = moment
            end = moment
        elif start is not None and moment is not None:
            end = moment
    if start is not None:
        stretches.append((start, end if end is not None else start))
    return stretches


def _messages_by_id(lines: list) -> dict:
    messages = {}
    for index, entry in enumerate(lines):
        if entry.get("type") != "assistant":
            continue
        message = entry.get("message")
        if not isinstance(message, dict):
            continue
        model = message.get("model") or ""
        if model == SYNTHETIC_MODEL:
            continue
        usage = message.get("usage")
        if not isinstance(usage, dict):
            continue
        message_id = message.get("id")
        key = message_id if message_id is not None else ("line", index)
        tokens = {name: int(usage.get(field) or 0) for name, field in BUCKETS}
        messages[key] = (model, tokens)
    return messages


def _entries_for_agent(agent: str, role: str, lines: list) -> list:
    stretches = _stretches(lines)
    totals = {}
    for model, tokens in _messages_by_id(lines).values():
        bucket = totals.setdefault(model, {name: 0 for name, _ in BUCKETS})
        for name, _ in BUCKETS:
            bucket[name] += tokens[name]
    return [
        {
            "role": role,
            "model": model,
            "agent": agent,
            "tokens": totals[model],
            "stretches": list(stretches),
        }
        for model in sorted(totals)
    ]


def _read_parent(path: pathlib.Path):
    meta_path = path.with_name(path.name[: -len(".jsonl")] + ".meta.json")
    try:
        meta = json.loads(meta_path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    if not isinstance(meta, dict):
        return None
    parent = meta.get("parentAgentId")
    return parent if isinstance(parent, str) else None


def _union_length(stretches: list) -> int:
    if not stretches:
        return 0
    ordered = sorted(stretches)
    total = 0.0
    start, end = ordered[0]
    for next_start, next_end in ordered[1:]:
        if next_start <= end:
            if next_end > end:
                end = next_end
        else:
            total += end - start
            start, end = next_start, next_end
    total += end - start
    return int(round(total))


def _below_parent(child_files: list, parent_files: list) -> bool:
    for child in child_files:
        for parent in parent_files:
            try:
                child["path"].relative_to(parent["path"].parent)
                return True
            except ValueError:
                continue
    return False


def agent_entries(projects: pathlib.Path, run_dir: pathlib.Path, tasks: Sequence[str]) -> list:
    wanted = set(tasks)
    run_reference = f"{run_dir.parent.name}/{run_dir.name}"
    run_pattern = re.compile(re.escape(run_reference) + r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])")

    agents = {}
    for path in sorted(projects.glob("*/*/subagents/**/agent-*.jsonl")):
        agent = path.name[len("agent-") : -len(".jsonl")]
        first = _entry_text(_first_user_entry(path))
        own_role = None
        if run_pattern.search(first) and {number for number in BRIEF_PATTERN.findall(first)} == wanted:
            own_role = "review" if REVIEW_PATTERN.search(first) else "build"
        agents.setdefault(agent, []).append(
            {"path": path, "own_role": own_role, "parent": _read_parent(path)}
        )

    roles = {}

    def resolve(agent: str, visiting: set):
        if agent in roles:
            return roles[agent]
        if agent in visiting or agent not in agents:
            return None
        visiting.add(agent)
        files = agents[agent]
        role = next((record["own_role"] for record in files if record["own_role"] is not None), None)
        parent = next((record["parent"] for record in files if record["parent"]), None)
        if parent is not None and parent in agents:
            parent_role = resolve(parent, visiting)
            if parent_role is not None and _below_parent(files, agents[parent]):
                role = parent_role
        visiting.discard(agent)
        roles[agent] = role
        return role

    for agent in sorted(agents):
        resolve(agent, set())

    entries = []
    for agent in sorted(agents):
        role = roles[agent]
        if role is None:
            continue
        for record in agents[agent]:
            entries.extend(_entries_for_agent(agent, role, _parse_lines(record["path"])))
    return entries


def usage_rows(entries: Sequence[dict]) -> list:
    grouped = {}
    for entry in entries:
        key = (entry["role"], entry["model"])
        group = grouped.setdefault(
            key,
            {
                "agents": set(),
                "tokens": {name: 0 for name, _ in BUCKETS},
                "stretches": [],
            },
        )
        group["agents"].add(entry["agent"])
        for name, _ in BUCKETS:
            group["tokens"][name] += entry["tokens"].get(name, 0)
        group["stretches"].extend(entry["stretches"])

    rows = []
    for role, model in sorted(grouped):
        group = grouped[(role, model)]
        row = {"role": role, "model": model, "agents": len(group["agents"])}
        row["active_s"] = _union_length(group["stretches"])
        for name, _ in BUCKETS:
            row[name] = group["tokens"][name]
        rows.append(row)
    return rows


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="task_metrics")
    parser.add_argument("--run-dir", required=True)
    parser.add_argument("--task", required=True)
    parser.add_argument("--lane", required=True, choices=("code", "design-doc", "knowledge"))
    parser.add_argument("--out", required=True)
    return parser.parse_args(list(argv))


def _projects_dir() -> pathlib.Path:
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    base = pathlib.Path(config) if config else pathlib.Path.home() / ".claude"
    return base / "projects"


def _read_usage_entries(run_dir: pathlib.Path, tasks: Sequence[str]) -> list:
    path = run_dir / "opencode" / "usage.jsonl"
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return []
    wanted = set(tasks)
    entries = []
    for index, raw in enumerate(data.splitlines()):
        line = _parse_line(raw)
        if line is None or str(line.get("task")) not in wanted:
            continue
        session = line.get("session")
        agent = session if isinstance(session, str) and session else ("line", index)
        tokens = {name: int(line.get(name) or 0) for name, _ in BUCKETS}
        start = line.get("start", 0)
        end = line.get("end", start)
        entries.append(
            {
                "role": "build",
                "model": str(line.get("model") or ""),
                "agent": agent,
                "tokens": tokens,
                "stretches": [(start, end)],
            }
        )
    return entries


def _ledger_facts(run_dir: pathlib.Path, task: str) -> dict:
    path = run_dir / "progress.md"
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    escaped = re.escape(task)
    round_pattern = re.compile(rf"^Task {escaped}: (?:fix|check) round (\d+)/")
    restart_pattern = re.compile(rf"^Task {escaped}: (?:opencode attempt \d+ started|fallback to sonnet)")
    attempt_fix_pattern = re.compile(rf"^Task {escaped}: opencode attempt (\d+) fix round")
    attempt_pattern = re.compile(rf"^Task {escaped}: opencode attempt (\d+) started")
    fallback_prefix = f"Task {task}: fallback to sonnet"
    pid_pattern = re.compile(rf"^OpenCode pid: (\S+) \(task {escaped}\)")
    session_pattern = re.compile(rf"^OpenCode session: (\S+) \(task {escaped}\)")

    highest_rounds = [0]
    attempt_fixes = set()
    attempts = set()
    pids = set()
    sessions = set()
    fallback = False
    for raw in text.splitlines():
        line = raw.lstrip("#-*> ")
        if restart_pattern.match(line):
            highest_rounds.append(0)
        match = round_pattern.match(line)
        if match:
            highest_rounds[-1] = max(highest_rounds[-1], int(match.group(1)))
        match = attempt_fix_pattern.match(line)
        if match:
            attempt_fixes.add(match.group(1))
        match = attempt_pattern.match(line)
        if match:
            attempts.add(match.group(1))
        if line.startswith(fallback_prefix):
            fallback = True
        match = pid_pattern.match(line)
        if match:
            pids.add(match.group(1))
        match = session_pattern.match(line)
        if match:
            sessions.add(match.group(1))
    return {
        "fix_rounds": sum(highest_rounds) + len(attempt_fixes),
        "opencode_attempts": len(attempts),
        "fallback": fallback,
        "started_runs": max(len(pids), len(sessions)),
    }


def _wall_seconds(entries: Sequence[dict]) -> int:
    stretches = [stretch for entry in entries for stretch in entry["stretches"]]
    if not stretches:
        return 0
    earliest = min(start for start, _ in stretches)
    latest = max(end for _, end in stretches)
    return int(round(latest - earliest))


def _format_model(model: str) -> str:
    name = model.rsplit("/", 1)[-1]
    if name.startswith("claude-"):
        name = name[len("claude-") :]
    return name


def _format_duration(seconds: int) -> str:
    if seconds < 60:
        return f"{seconds}s"
    minutes, rest = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m{rest}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes}m"


def _format_count(value: int) -> str:
    if value < 1000:
        return str(value)
    if value < 1_000_000:
        return f"{value / 1000:.1f}k"
    return f"{value / 1_000_000:.1f}M"


def _short_form(record: dict) -> str:
    parts = []
    for row in record["usage"]:
        total_in = row["input"] + row["cache_write"] + row["cache_read"]
        parts.append(
            f"{row['role']} {_format_model(row['model'])} {_format_duration(row['active_s'])} "
            f"{_format_count(total_in)} in {_format_count(row['output'])} out"
        )
    parts.append(f"fixes {record['fix_rounds']}")
    parts.append(f"wall {_format_duration(record['wall_s'])}")
    if record["incomplete"]:
        parts.append("metrics incomplete: " + ", ".join(record["incomplete"]))
    return " — " + "; ".join(parts)


def main(argv: Sequence[str]) -> int:
    args = _parse_args(argv)
    run_dir = pathlib.Path(args.run_dir)
    out = pathlib.Path(args.out)
    tasks = args.task.split(",")
    try:
        transcript_entries = agent_entries(_projects_dir(), run_dir, tasks)
        opencode_entries = _read_usage_entries(run_dir, tasks)
        facts = _ledger_facts(run_dir, tasks[0])
        entries = transcript_entries + opencode_entries
        rows = usage_rows(entries)
        build_present = any(entry["role"] == "build" for entry in transcript_entries) or (
            not facts["fallback"] and bool(opencode_entries)
        )
        review_present = any(entry["role"] == "review" for entry in transcript_entries)
        incomplete = []
        if not build_present:
            incomplete.append("build")
        if args.lane != "design-doc" and not review_present:
            incomplete.append("review")
        if facts["started_runs"] > len(opencode_entries):
            incomplete.append("opencode")
        record = {
            "plan": run_dir.name,
            "tasks": tasks,
            "lane": args.lane,
            "fix_rounds": facts["fix_rounds"],
            "opencode_attempts": facts["opencode_attempts"],
            "fallback": facts["fallback"],
            "wall_s": _wall_seconds(entries),
            "incomplete": incomplete,
            "usage": rows,
        }
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        ignore = out.parent / ".gitignore"
        if not ignore.exists() and not ignore.is_symlink():
            ignore.write_text("*\n", encoding="utf-8")
    except OSError as error:
        print(f"task_metrics: {out}: {error}", file=sys.stderr)
        return 1
    print(_short_form(record))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
