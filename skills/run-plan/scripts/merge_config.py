from __future__ import annotations
from typing import NamedTuple


class ConfigError(Exception):
    pass


class Rule(NamedTuple):
    checks: list
    compare: list
    protected: list
    evaluated: list


def load(path: str, repo: str) -> Rule:
    return Rule([], [], [], [])
