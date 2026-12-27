#!/usr/bin/env python3
from __future__ import annotations

import json
import pathlib
import re
from datetime import datetime
from typing import Sequence

BRIEF_PATTERN = re.compile(r"task-(\d+)-brief\.md")
REVIEW_PATTERN = re.compile(r"review-[0-9a-f]+\.\.[0-9a-f]+\.diff")
BUCKETS = (
    ("input", "input_tokens"),
    ("cache_write", "cache_creation_input_tokens"),
    ("cache_read", "cache_read_input_tokens"),
    ("output", "output_tokens"),
)


def _parse_lines(path: pathlib.Path) -> list:
    lines = []
    with path.open(encoding="utf-8") as handle:
        for raw in handle:
            try:
                entry = json.loads(raw)
            except ValueError:
                continue
            if isinstance(entry, dict):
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


def _first_text(lines: list) -> str:
    if not lines:
        return ""
    message = lines[0].get("message")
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
        usage = message.get("usage")
        if not isinstance(usage, dict):
            continue
        message_id = message.get("id")
        key = message_id if message_id is not None else ("line", index)
        tokens = {name: int(usage.get(field) or 0) for name, field in BUCKETS}
        messages[key] = (message.get("model") or "", tokens)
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
    if not meta_path.exists():
        return None
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except ValueError:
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


def agent_entries(projects: pathlib.Path, run_dir: pathlib.Path, tasks: Sequence[int]) -> list:
    wanted = set(tasks)
    run_reference = f"{run_dir.parent.name}/{run_dir.name}"
    run_pattern = re.compile(re.escape(run_reference) + r"(?![A-Za-z0-9_-])")

    records = {}
    for path in sorted(projects.glob("*/*/subagents/**/agent-*.jsonl")):
        agent = path.name[len("agent-") : -len(".jsonl")]
        lines = _parse_lines(path)
        first = _first_text(lines)
        records[agent] = {
            "path": path,
            "lines": lines,
            "parent": _read_parent(path),
            "review": REVIEW_PATTERN.search(first) is not None,
            "matches": (
                run_pattern.search(first) is not None
                and {int(number) for number in BRIEF_PATTERN.findall(first)} == wanted
            ),
        }

    roles = {}

    def resolve(agent: str, visiting: set):
        if agent in roles:
            return roles[agent]
        if agent in visiting or agent not in records:
            return None
        visiting.add(agent)
        record = records[agent]
        parent = record["parent"]
        if parent is None:
            role = ("review" if record["review"] else "build") if record["matches"] else None
        else:
            parent_record = records.get(parent)
            if parent_record is None:
                role = None
            else:
                try:
                    record["path"].relative_to(parent_record["path"].parent)
                except ValueError:
                    role = None
                else:
                    role = resolve(parent, visiting)
        visiting.discard(agent)
        if role is not None:
            roles[agent] = role
        return role

    for agent in sorted(records):
        resolve(agent, set())

    entries = []
    for agent in sorted(roles):
        entries.extend(_entries_for_agent(agent, roles[agent], records[agent]["lines"]))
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
