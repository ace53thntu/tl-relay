"""Two-layer configuration: a neutral repo file merged with the home file."""
import os
import pathlib

from runtime import yamlio

MAPPING_BLOCKS = ("project", "install", "tracker", "neutrality")


class ConfigError(Exception):
    pass


HOME_VARS = ("TL_RELAY_HOME",)
HOME_FILES = ("tl-relay.yaml",)


def default_home():
    for name in HOME_VARS:
        if os.environ.get(name):
            return pathlib.Path(os.environ[name])
    home = pathlib.Path.home()
    return home / ".tl-relay"


def default_repo():
    return pathlib.Path(os.environ.get("TL_RELAY_REPO") or pathlib.Path(__file__).resolve().parents[2])


def home_file(home):
    for name in HOME_FILES:
        if (pathlib.Path(home) / name).is_file():
            return pathlib.Path(home) / name
    return pathlib.Path(home) / HOME_FILES[0]


def merge(repo_doc, home_doc):
    merged = dict(repo_doc)
    for key, value in home_doc.items():
        if value is None and key in merged:
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def check_blocks(doc, path):
    for key in MAPPING_BLOCKS:
        if key in doc and doc[key] is not None and not isinstance(doc[key], dict):
            raise ConfigError("%s: %s must be a mapping" % (path, key))


def _read(path):
    if not path.is_file():
        return {}
    try:
        doc = yamlio.load(path)
    except yamlio.YamlError as exc:
        raise ConfigError("%s: %s" % (path, exc))
    if not isinstance(doc, dict):
        raise ConfigError("%s: the top level must be a mapping" % path)
    check_blocks(doc, path)
    return doc


def load(repo, home):
    return merge(_read(pathlib.Path(repo) / "maintainer" / "tl-relay.yaml"), _read(home_file(home)))


COMMIT_GUARD_TEXTS = ("owner", "ticket_prefix", "cherry_pick_prefix")
COMMIT_GUARD_LISTS = ("other_subjects", "epic_titles", "protected_branches", "translations", "local_folders")


def commit_guard(cfg):
    block = cfg.get("commit_guard")
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ConfigError("commit_guard must be a mapping")
    for key in block:
        if key not in (*COMMIT_GUARD_TEXTS, *COMMIT_GUARD_LISTS, "denied_texts"):
            raise ConfigError("commit_guard.%s is not a known key" % key)
    found = {}
    for key in COMMIT_GUARD_TEXTS:
        found[key] = "" if block.get(key) is None else block[key]
        if not isinstance(found[key], str) or key == "owner" and not found[key]:
            raise ConfigError("commit_guard.%s must be a text" % key)
    for key in COMMIT_GUARD_LISTS:
        found[key] = [] if block.get(key) is None else block[key]
        if not isinstance(found[key], list) or not all(isinstance(item, str) and item for item in found[key]):
            raise ConfigError("commit_guard.%s must be a list of texts" % key)
    found["denied_texts"] = {} if block.get("denied_texts") is None else block["denied_texts"]
    if not isinstance(found["denied_texts"], dict) or not all(_texts(texts) for texts in found["denied_texts"].values()):
        raise ConfigError("commit_guard.denied_texts must map a file pattern to a list of texts")
    return found


def _texts(value):
    return isinstance(value, list) and all(isinstance(item, str) and item for item in value)


def command_guard(cfg):
    block = cfg.get("command_guard")
    if block is None:
        return None
    if not isinstance(block, dict):
        raise ConfigError("command_guard must be a mapping")
    found = {"limited_tests": [], "max_workers": 1, "confirm": [], "repo_scripts": {}, "accounts": {}, "worktree_root": "",
             "keep_worktrees": [], "lint_before": {}, "page_switches": False}
    for key, value in block.items():
        if key not in found:
            raise ConfigError("command_guard.%s is not a known key" % key)
        if value is not None:
            found[key] = value
    if not _texts(found["limited_tests"]):
        raise ConfigError("command_guard.limited_tests must be a list of texts")
    if type(found["max_workers"]) is not int or found["max_workers"] < 1:
        raise ConfigError("command_guard.max_workers must be a whole number of 1 or more")
    if not _texts(found["confirm"]) or any(len(item.split()) != 2 for item in found["confirm"]):
        raise ConfigError("command_guard.confirm must be a list of a program and a flag, such as 'acme-cli --yes'")
    if not isinstance(found["repo_scripts"], dict) or not all(_texts(names) for names in found["repo_scripts"].values()):
        raise ConfigError("command_guard.repo_scripts must map a repository to a list of texts")
    if not isinstance(found["accounts"], dict) or not _texts(list(found["accounts"].values())):
        raise ConfigError("command_guard.accounts must map a GitHub owner to an account")
    root = found["worktree_root"]
    if not isinstance(root, str) or root and not os.path.isabs(os.path.expanduser(root)):
        raise ConfigError("command_guard.worktree_root must be an absolute path")
    found["worktree_root"] = os.path.expanduser(root)
    if not _texts(found["keep_worktrees"]):
        raise ConfigError("command_guard.keep_worktrees must be a list of texts")
    if not isinstance(found["page_switches"], bool):
        raise ConfigError("command_guard.page_switches must be true or false")
    lints = found["lint_before"]
    if not isinstance(lints, dict) or not _texts(list(lints.values())) or not all(map(os.path.isabs, lints.values())):
        raise ConfigError("command_guard.lint_before must map a command to the absolute path of a Python script")
    return found


def protected_checkouts(cfg):
    paths = cfg.get("protected_checkouts")
    if paths is None:
        return []
    if not isinstance(paths, list):
        raise ConfigError("protected_checkouts must be a list of absolute paths")
    found = []
    for path in paths:
        if not isinstance(path, str):
            raise ConfigError("protected_checkouts must be a list of absolute paths")
        expanded = os.path.expanduser(path)
        if expanded != "/":
            expanded = expanded.rstrip("/")
        if not expanded or not os.path.isabs(expanded):
            raise ConfigError("protected_checkouts must be a list of absolute paths")
        found.append(expanded)
    return found
