#!/usr/bin/env python3
import argparse, collections, json, os, re, subprocess, sys
from datetime import datetime, timedelta

TAG = re.compile(r"tlr-[0-9a-f]{16}")
DENIAL = re.compile(r"^(?:(\d+) duplicate reports? for )?Sandbox: (.+?)\(\d+\) allow \S+ (.+?)\n")
NONINTERACTIVE = "log run noninteractively"


def programs_by_tag(tl_home, shapes):
    found = {}
    path = os.path.join(tl_home, "secret-guard", "commands.jsonl")
    try:
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue
                if shapes:
                    found[entry.get("tag")] = entry.get("shape") or entry.get("program", "")
                else:
                    found[entry.get("tag")] = entry.get("program", "")
    except OSError:
        pass
    return found


def count_file_reads(tl_home, since, counts):
    try:
        with open(os.path.join(tl_home, "secret-guard", "files.jsonl"), encoding="utf-8") as fh:
            for line in fh:
                try:
                    entry = json.loads(line)
                    when = entry["time"][:19].replace("T", " ")
                    if when >= since:
                        counts[("file tool", entry["tool"], entry["path"])] += 1
                except (ValueError, KeyError, TypeError):
                    continue
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(prog="secret-guard-report")
    parser.add_argument("--since", default=(datetime.now() - timedelta(hours=24)).strftime("%Y-%m-%d %H:%M:%S"))
    parser.add_argument("--shapes", action="store_true")
    args = parser.parse_args()
    tl_home = os.environ.get("TL_RELAY_HOME")
    if not tl_home:
        sys.stderr.write("secret-guard-report: TL_RELAY_HOME is not set\n")
        return 1
    result = subprocess.run(["log", "show", "--style", "ndjson", "--start", args.since,
                             "--predicate", 'eventMessage CONTAINS "tlr-"'], capture_output=True)
    if result.returncode != 0:
        sys.stderr.write("secret-guard-report: log show failed\n" + result.stderr.decode("utf-8", "replace"))
        return 1
    programs = programs_by_tag(tl_home, args.shapes)
    counts = collections.Counter()
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        try:
            message = json.loads(line).get("eventMessage", "")
        except (ValueError, AttributeError):
            continue
        if message.startswith(NONINTERACTIVE):
            continue
        denial = DENIAL.match(message)
        tag = TAG.search(message)
        if denial and tag:
            repeats, process, path = denial.groups()
            counts[(programs.get(tag.group(0), "unknown"), process, path)] += int(repeats or 1)
    count_file_reads(tl_home, args.since, counts)
    for (program, process, path), count in sorted(counts.items(), key=lambda item: (-item[1], item[0])):
        print(f"{count} {program} | {process} | {path}")
    return 0


sys.exit(main())
