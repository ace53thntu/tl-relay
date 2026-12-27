from __future__ import annotations
import json
import pathlib
import re
from typing import NamedTuple, Sequence

LIST_KEYS = ("command", "source", "tests", "run", "skip")
REQUIRED_KEYS = ("runner", "command", "source", "tests", "run")
TEST_SUFFIXES = tuple(
    f".{kind}.{form}"
    for extension in ("js", "ts", "jsx", "tsx")
    for form in (extension, f"c{extension}", f"m{extension}")
    for kind in ("test", "spec")
)


class ProfileError(Exception):
    pass


class Profile(NamedTuple):
    command: list
    source: list
    tests: list
    run: list
    skip: list

    def is_test(self, path: str) -> bool:
        return matches(path, self.tests)

    def is_source(self, path: str) -> bool:
        return matches(path, self.source) and not self.is_test(path)

    def is_runnable(self, path: str) -> bool:
        return self.is_test(path) and matches(path, self.run) and not matches(path, self.skip)

    def is_unrun_test(self, path: str) -> bool:
        return self.is_test(path) and not self.is_runnable(path) and path.endswith(TEST_SUFFIXES)


def _pattern_regex(pattern: str) -> re.Pattern:
    parts = []
    index = 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            parts.append("(?:[\\s\\S]*/)?")
            index += 3
        elif pattern.startswith("**", index):
            parts.append("[\\s\\S]*")
            index += 2
        elif pattern[index] == "*":
            parts.append("[^/]*")
            index += 1
        elif pattern[index] == "?":
            parts.append("[^/]")
            index += 1
        else:
            parts.append(re.escape(pattern[index]))
            index += 1
    return re.compile("".join(parts))


def matches(path: str, patterns: Sequence[str]) -> bool:
    positive = False
    for pattern in patterns:
        if pattern.startswith("!"):
            if _pattern_regex(pattern[1:]).fullmatch(path):
                return False
        elif _pattern_regex(pattern).fullmatch(path):
            positive = True
    return positive


def _read_object(path: str) -> dict:
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError) as error:
        raise ProfileError(f"cannot read profile {path}: {error}") from error
    if not isinstance(data, dict):
        raise ProfileError(f"profile {path} must hold one JSON object, got {type(data).__name__}")
    return data


def _string_list(data: dict, key: str) -> list:
    value = data[key]
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ProfileError(f"{key} must be a list of strings, got {value!r}")
    if key != "skip" and not value:
        raise ProfileError(f"{key} must not be empty")
    return list(value)


def _check_patterns(key: str, patterns: list) -> None:
    if key != "skip" and not any(not pattern.startswith("!") for pattern in patterns):
        raise ProfileError(f"{key} needs at least one pattern without '!'")
    for pattern in patterns:
        body = pattern[1:] if pattern.startswith("!") else pattern
        if (not body or body.startswith("/") or body.startswith("./") or body.endswith("/")
                or "{" in body or "}" in body):
            raise ProfileError(f"{key} has a pattern that can never match: {pattern!r}")


def load(path: str) -> Profile:
    data = _read_object(path)
    unknown = sorted(set(data) - set(REQUIRED_KEYS) - {"skip"})
    if unknown:
        raise ProfileError(f"unknown profile key: {', '.join(unknown)}")
    missing = [key for key in REQUIRED_KEYS if key not in data]
    if missing:
        raise ProfileError(f"missing profile key: {', '.join(missing)}")
    if data["runner"] != "vitest":
        raise ProfileError(f"runner must be 'vitest', got {data['runner']!r}")
    values = {key: _string_list(data, key) for key in LIST_KEYS if key != "skip"}
    values["skip"] = _string_list(data, "skip") if "skip" in data else []
    for key in ("source", "tests", "run", "skip"):
        _check_patterns(key, values[key])
    command = values["command"]
    if command.count("{files}") != 1:
        raise ProfileError(f"command must hold exactly one {{files}} item, got {command!r}")
    if not any("{report}" in item for item in command):
        raise ProfileError(f"command must hold an item containing {{report}}, got {command!r}")
    return Profile(values["command"], values["source"], values["tests"], values["run"], values["skip"])
