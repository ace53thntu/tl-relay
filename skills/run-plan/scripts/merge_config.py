from __future__ import annotations
import datetime
import json
import os
import pathlib
import subprocess
from typing import NamedTuple, Optional

import red_profile

PATTERN_KEYS = ("protected", "evaluated")
RULE_KEYS = ("checks", "compare") + PATTERN_KEYS
MERGE_TAG = "tag:yaml.org,2002:merge"
SYSTEM_RUBY = "/usr/bin/ruby"
RUBY_READER = """
require "yaml"
require "json"
require "date"

def check(node, anchors)
  anchors[node.anchor] = node if node.respond_to?(:anchor) && node.anchor && !node.is_a?(Psych::Nodes::Alias)
  unless node.is_a?(Psych::Nodes::Mapping)
    return (node.children || []).each { |child| check(child, anchors) }
  end
  seen = {}
  node.children.each_slice(2) do |key, value|
    check(key, anchors)
    key = anchors[key.anchor] if key.is_a?(Psych::Nodes::Alias)
    if key.is_a?(Psych::Nodes::Scalar)
      abort "merge key << is not allowed" if key.value == "<<" || key.tag == ARGV[1]
      abort "repeated key: #{key.value}" if seen[key.value]
      seen[key.value] = true
    end
    check(value, anchors)
  end
end

text = File.read(ARGV[0])
documents = Psych.parse_stream(text).children
abort "the file must hold one document" if documents.size > 1
documents.each { |document| check(document, {}) }
data = documents.empty? ? nil : YAML.safe_load(text, permitted_classes: [Date, Time], aliases: true)
puts JSON.generate([data])
"""


class ConfigError(Exception):
    pass


class Rule(NamedTuple):
    checks: list
    compare: list
    protected: list
    evaluated: list


def _check_node(node, visited: set) -> None:
    if id(node) in visited:
        return
    visited.add(id(node))
    if node.id == "sequence":
        for item in node.value:
            _check_node(item, visited)
    elif node.id == "mapping":
        seen = set()
        for key, value in node.value:
            if key.id == "scalar":
                if key.value == "<<" or key.tag == MERGE_TAG:
                    raise ConfigError("merge key << is not allowed")
                if key.value in seen:
                    raise ConfigError(f"repeated key: {key.value}")
                seen.add(key.value)
            _check_node(key, visited)
            _check_node(value, visited)


def _dates_as_text(value):
    if isinstance(value, dict):
        return {_dates_as_text(key): _dates_as_text(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_dates_as_text(item) for item in value]
    return str(value) if isinstance(value, datetime.date) else value


def _read_yaml(path: str):
    try:
        import yaml
    except ImportError:
        return _read_yaml_with_ruby(path)
    try:
        text = pathlib.Path(path).read_text()
        documents = list(yaml.compose_all(text))
        if len(documents) > 1:
            raise ConfigError("the file must hold one document")
        for document in documents:
            _check_node(document, set())
        return _dates_as_text(yaml.safe_load(text))
    except Exception as error:
        raise ConfigError(f"cannot read {path}: {error}") from error


def _read_yaml_with_ruby(path: str):
    ruby = SYSTEM_RUBY if os.path.exists(SYSTEM_RUBY) else "ruby"
    try:
        done = subprocess.run([ruby, "-e", RUBY_READER, path, MERGE_TAG], capture_output=True, text=True, check=True)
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
