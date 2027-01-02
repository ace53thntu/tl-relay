from __future__ import annotations
import json
import os
import subprocess
from typing import NamedTuple, Optional

import red_profile

PATTERN_KEYS = ("protected", "evaluated")
RULE_KEYS = ("checks", "compare") + PATTERN_KEYS
SYSTEM_RUBY = "/usr/bin/ruby"
RUBY_READER = """
require "yaml"
require "json"
require "date"

def check(node, anchors, targets)
  case node
  when Psych::Nodes::Alias then targets[node.object_id] = anchors[node.anchor]
  when Psych::Nodes::Mapping
    anchors[node.anchor] = node if node.anchor
    seen = {}
    node.children.each_slice(2) do |key, value|
      check(key, anchors, targets)
      key = targets[key.object_id] if key.is_a?(Psych::Nodes::Alias)
      if key.is_a?(Psych::Nodes::Scalar)
        abort "merge key << is not allowed" if key.value == "<<" || key.tag == "tag:yaml.org,2002:merge"
        abort "repeated key: #{key.value}" if seen[key.value]
        seen[key.value] = true
      end
      check(value, anchors, targets)
    end
  else
    anchors[node.anchor] = node if node.respond_to?(:anchor) && node.anchor
    (node.children || []).each { |child| check(child, anchors, targets) }
  end
end

def require_strings(node, name, targets, seen)
  node = targets[node.object_id] if node.is_a?(Psych::Nodes::Alias)
  return if node.nil? || seen[node.object_id]
  seen[node.object_id] = true
  plain = node.is_a?(Psych::Nodes::Scalar) && !node.quoted
  if node.tag || (plain && !SCANNER.tokenize(node.value).is_a?(String))
    abort "#{name} must be a string as written, without a tag: #{node.respond_to?(:value) ? node.value.inspect : node.tag}"
  end
  if node.is_a?(Psych::Nodes::Mapping)
    node.children.each_slice(2) do |key, value|
      require_strings(key, "a key of #{name}", targets, seen)
      require_strings(value, "#{name}.#{key.respond_to?(:value) ? key.value : key.anchor}", targets, seen)
    end
  else
    (node.children || []).each { |child| require_strings(child, name, targets, seen) }
  end
end

def entries(node, targets)
  node = targets[node.object_id] if node.is_a?(Psych::Nodes::Alias)
  return [] unless node.is_a?(Psych::Nodes::Mapping)
  node.children.each_slice(2).map do |key, value|
    key = targets[key.object_id] if key.is_a?(Psych::Nodes::Alias)
    abort "a key must not carry a tag: #{key.tag}" if key.tag
    [key.is_a?(Psych::Nodes::Scalar) ? key.value : nil, value]
  end
end

READ_KEYS = ["approve", "merge"]
SCANNER = Psych::ScalarScanner.new(Psych::ClassLoader.new)
text = File.read(ARGV[0])
documents = Psych.parse_stream(text).children
abort "the file must hold one document" if documents.size > 1
documents.each do |document|
  targets = {}
  check(document, {}, targets)
  entries(document.children.first, targets).each do |name, block|
    next unless name == "autonomy"
    entries(block, targets).each do |key, value|
      require_strings(value, "autonomy.#{key}", targets, {}) if READ_KEYS.include?(key)
    end
  end
end
data = documents.empty? ? nil : YAML.safe_load(text, permitted_classes: [Date, Time, Symbol], aliases: true)
if data.is_a?(Hash)
  data = data.select { |key, _| key == "autonomy" }
  block = data["autonomy"]
  data["autonomy"] = block.select { |key, _| READ_KEYS.include?(key) } if block.is_a?(Hash)
end
puts JSON.generate([data])
"""


class ConfigError(Exception):
    pass


class Rule(NamedTuple):
    checks: list
    compare: list
    protected: list
    evaluated: list


def _read_yaml(path: str):
    ruby = SYSTEM_RUBY if os.path.exists(SYSTEM_RUBY) else "ruby"
    try:
        done = subprocess.run([ruby, "-e", RUBY_READER, path], capture_output=True, text=True, check=True)
        return json.loads(done.stdout)[0]
    except subprocess.CalledProcessError as error:
        raise ConfigError(f"cannot read {path}: {error.stderr.strip()}") from error
    except (OSError, ValueError) as error:
        raise ConfigError(f"cannot read {path} with ruby: {error}") from error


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
