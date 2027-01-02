from __future__ import annotations
import json
import pathlib
import subprocess
from typing import NamedTuple, Optional

import red_profile

PATTERN_KEYS = ("protected", "evaluated")
RULE_KEYS = ("checks", "compare") + PATTERN_KEYS
RUBY_READER = ('require "yaml"; require "json"; '
               'puts JSON.generate([YAML.safe_load(File.read(ARGV[0]), aliases: true)])')


class ConfigError(Exception):
    pass


class Rule(NamedTuple):
    checks: list
    compare: list
    protected: list
    evaluated: list


def _read_yaml(path: str):
    try:
        import yaml
    except ImportError:
        return _read_yaml_with_ruby(path)
    try:
        return yaml.safe_load(pathlib.Path(path).read_text())
    except Exception as error:
        raise ConfigError(f"cannot read {path}: {error}") from error


def _read_yaml_with_ruby(path: str):
    try:
        done = subprocess.run(["ruby", "-e", RUBY_READER, path], capture_output=True, text=True, check=True)
        return json.loads(done.stdout)[0]
    except subprocess.CalledProcessError as error:
        raise ConfigError(f"cannot read {path}: {error.stderr.strip()}") from error
    except (OSError, ValueError) as error:
        raise ConfigError(f"cannot read {path} without PyYAML or ruby: {error}") from error


def _mapping(key: str, value) -> dict:
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be a mapping, got {value!r}")
    return value


def _is_command(value) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(item, str) for item in value)


def _patterns(key: str, rule: dict) -> list:
    patterns = rule.get(key, [])
    if not isinstance(patterns, list) or not all(isinstance(item, str) for item in patterns):
        raise ConfigError(f"{key} must be a list of strings, got {patterns!r}")
    if patterns:
        try:
            red_profile._check_patterns(key, patterns)
        except red_profile.ProfileError as error:
            raise ConfigError(str(error)) from error
    return patterns


def _rule(repo: str, value) -> Rule:
    rule = _mapping(f"autonomy.merge.{repo}", value)
    unknown = sorted(str(key) for key in set(rule) - set(RULE_KEYS))
    if unknown:
        raise ConfigError(f"unknown merge rule key: {', '.join(unknown)}")
    checks = rule.get("checks")
    if not isinstance(checks, list) or not checks or not all(_is_command(check) for check in checks):
        raise ConfigError(f"checks must be a list of commands, each a list of strings, got {checks!r}")
    if "compare" in rule and not _is_command(rule["compare"]):
        raise ConfigError(f"compare must be a list of strings, got {rule['compare']!r}")
    return Rule(checks, rule.get("compare", []), *(_patterns(key, rule) for key in PATTERN_KEYS))


def load(path: str, repo: str) -> Optional[Rule]:
    config = _read_yaml(path)
    if config is None:
        return None
    config = _mapping(path, config)
    if "autonomy" not in config:
        return None
    autonomy = _mapping("autonomy", config["autonomy"])
    approve = autonomy.get("approve", "gates")
    if approve == "gates":
        return None
    if approve != "goal":
        raise ConfigError(f"autonomy.approve must be 'goal' or 'gates', got {approve!r}")
    merge = _mapping("autonomy.merge", autonomy.get("merge", {}))
    return _rule(repo, merge[repo]) if repo in merge else None
