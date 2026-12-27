#!/usr/bin/env python3
# PreToolUse/Bash: denies Git commands that can lose work in a shared checkout.
import fnmatch
import json
import os
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from runtime import config, shared_checkout, shell_git

GIT_WORD = re.compile(r"\bgit\b")
RISKY_WORD = re.compile(r"\b(?:stash|restore|checkout|switch|reset|clean|commit)\b|--autostash")
CREATOR = re.compile(r"\b(?:worktree\s+add|mkdir|mktemp|clone|init|cp)\b")
WORKTREE_ADD = re.compile(r"\bworktree\s+add\b")
BRACE_GROUP = re.compile(r"\{([^{}]*)\}")
WORD_SPLIT = re.compile(r'''[\s'"`;&|()<>=]+''')
UNCLEAR = (
    "The folder of this git command is not clear, and it may be a checkout that several sessions share. "
    "Write the folder as an absolute path in `git -C <path>`, or split the command into simpler ones, then run it again."
)


def is_risky(command: str) -> bool:
    first = GIT_WORD.search(command)
    return first is not None and RISKY_WORD.search(command, first.end()) is not None


def brace_list(text):
    """Return the match of the first brace group that holds a comma."""
    return next((match for match in BRACE_GROUP.finditer(text) if "," in match.group(1)), None)


def without_folder_options(options):
    kept, i = [], 0
    while i < len(options):
        if options[i] == "-C":
            i += 2 if i + 1 < len(options) else 1
        else:
            kept.append(options[i])
            i += 1
    return kept


def ask_git(call, *args):
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(call.env)
    folder = call.cwd
    options = list(call.options)
    if not folder or not os.path.isdir(folder):
        folder = call_folder(call)
        if folder is None or not os.path.isdir(folder):
            return None
        options = without_folder_options(options)
    try:
        return subprocess.run(["git", *options, *args], cwd=folder, env=env,
                              capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None


def call_folder(call):
    folder, i = call.cwd, 0
    while i < len(call.options):
        if call.options[i] == "-C" and i + 1 < len(call.options) and folder is not None:
            folder = os.path.join(folder, call.options[i + 1])
            i += 2
        else:
            i += 1
    return os.path.normpath(folder) if folder is not None else None


def call_folder_known(call, folder):
    if folder is None or call.cwd is None:
        return False
    values = tuple(call.options) + tuple(call.env.values())
    if any(shell_git.unknown(value) for value in values):
        return False
    return not any(char in folder for char in "*?[{") or os.path.exists(folder)


def is_within(path, root):
    path, root = os.path.normpath(path), os.path.normpath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def origin_inside(origin, protected):
    if not origin:
        return False
    real = os.path.realpath(origin)
    return any(real != os.path.realpath(path) and is_within(real, os.path.realpath(path))
               for path in protected)


def origin_is_parent(origin, protected):
    if not origin or not os.path.isabs(origin):
        return False
    real = os.path.realpath(origin)
    return any(is_within(os.path.realpath(path), real) for path in protected)


def rev_parse_match(result, protected):
    if result is None or result.returncode != 0 or not result.stdout.strip():
        return None
    real = os.path.realpath(result.stdout.strip())
    return next((path for path in protected if os.path.realpath(path) == real), None)


def top_match(call, protected):
    return rev_parse_match(ask_git(call, "rev-parse", "--show-toplevel"), protected)


def common_folder(call):
    result = ask_git(call, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if result is None or result.returncode != 0 or not result.stdout.strip():
        return None
    return os.path.realpath(result.stdout.strip())


def shared_stash_match(name, call, protected):
    if name not in shared_checkout.STASH_DELETIONS:
        return None
    common = common_folder(call)
    if common is None:
        return None
    for path in protected:
        listed = shell_git.GitCall(path, (), {}, ())
        if top_match(listed, (path,)) is None:
            continue
        if common_folder(listed) == common:
            return path
    return None


def stands_in_protected(name, cwd, protected):
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return False
    call = shell_git.GitCall(cwd, (), {}, ())
    return top_match(call, protected) is not None or shared_stash_match(name, call, protected) is not None


def ls_file(call, word):
    listed = ask_git(call, "ls-files", "--error-unmatch", "--", word)
    return listed is not None and listed.returncode == 0


def tracked_file(call, word, subfolders=False):
    verify = ask_git(call, "rev-parse", "--verify", "--quiet", word + "^{commit}")
    if verify is None or verify.returncode == 0:
        return False
    if ls_file(call, word):
        return True
    return subfolders and ls_file(call, ":(top,glob)**/" + word)


def is_path(word, call, protected):
    if word == "-":
        return False
    if brace_list(word):
        return True
    if shell_git.unknown(word):
        return True
    folder = call_folder(call)
    if folder is not None and call_folder_known(call, folder) and os.path.exists(folder):
        return tracked_file(call, word)
    return any(tracked_file(shell_git.GitCall(path, (), {}, ()), word, True) for path in protected)


def existing_parent(folder):
    current = folder
    while not os.path.isdir(current):
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent
    return current


def text_holds_protected(command, protected):
    return any(re.search(re.escape(path) + r"(?![\w.-])", command) for path in protected)


def word_reaches(word, origin, protected, patterns=False):
    if not word:
        return False
    text = os.path.expanduser(word) if word.startswith("~") else word
    if not os.path.isabs(text):
        if origin is None or origin_inside(origin, protected):
            return False
        text = os.path.join(origin, text)
    if patterns:
        text = os.path.normpath(text)
        if any(char in text for char in "*?["):
            return pattern_reaches(text, protected)
    real = os.path.realpath(text)
    return any(is_within(real, os.path.realpath(path)) for path in protected)


def raw_words_reach(command, origins, protected):
    for word in dict.fromkeys(WORD_SPLIT.split(command)):
        if word and any(word_reaches(word, origin, protected) for origin in origins):
            return True
    return False


def brace_candidates(text):
    if any(char.isspace() for char in text):
        return []
    match = brace_list(text)
    if not match or any(char.isspace() for char in match.group(1)):
        return []
    return [text[:match.start()] + part + text[match.end():] for part in match.group(1).split(",")]


def word_candidates(word):
    candidates = []
    for text in [word] + word.split():
        if not text:
            continue
        if text not in candidates:
            candidates.append(text)
        for candidate in brace_candidates(text):
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def pattern_reaches(pattern, protected):
    parts = pattern.split(os.sep)
    at = next((i for i, part in enumerate(parts) if any(char in part for char in "*?[")), None)
    if at is None:
        return False
    prefix = os.path.realpath(os.sep.join(parts[:at]) or os.sep)
    names = [part for part in os.path.join(prefix, os.sep.join(parts[at:])).split(os.sep) if part]
    for path in protected:
        target = [part for part in os.path.realpath(path).split(os.sep) if part]
        if len(names) >= len(target) and all(
                fnmatch.fnmatchcase(name, part) for part, name in zip(names, target)):
            return True
    return False


def named_words_reach(entries, cwd, protected):
    for folder, word in entries:
        origin = folder if folder is not None else cwd
        if any(word_reaches(candidate, origin, protected, patterns=True) for candidate in word_candidates(word)):
            return True
    return False


def absolute_start(value):
    cut = next((i for i, char in enumerate(value) if char in "$`*?[{"), len(value))
    if cut == len(value):
        start = value
    else:
        slash = value.rfind("/", 0, cut)
        if slash < 0:
            return None
        start = value[:slash] or "/"
    return os.path.normpath(start) if os.path.isabs(start) else None


def named_origins(entries, protected):
    origins = []
    for folder, word in entries:
        for origin in (folder, absolute_start(word)):
            if origin and origin not in origins and origin_is_parent(origin, protected):
                origins.append(origin)
    return origins


def call_outside_protected(call, protected):
    if call.env or len(call.options) != 2 or call.options[0] != "-C":
        return False
    start = absolute_start(call.options[1])
    if start is None:
        return False
    real = os.path.realpath(start)
    return not any(is_within(real, os.path.realpath(path)) or is_within(os.path.realpath(path), real)
                   for path in protected)


def may_be_protected(command, call, name, cwd, protected):
    if call is not None and call_outside_protected(call, protected):
        return False
    if stands_in_protected(name, cwd, protected) or text_holds_protected(command, protected):
        return True
    try:
        entries = shell_git.named_paths(command, cwd, os.environ)
    except ValueError:
        entries = None
    origins = [cwd]
    if entries is not None:
        origins.extend(named_origins(entries, protected))
    if raw_words_reach(command, origins, protected):
        return True
    if entries is None:
        return False
    return named_words_reach(entries, cwd, protected)


def blocked_text(name, listed):
    return (
        "`%s` is blocked in %s. Several sessions share this checkout, and the command can lose the "
        "uncommitted work of another one. Copy your files to a worktree and commit them there. "
        "`git pull --ff-only` still works here. When this command must run here, ask the operator to run it."
        % (name, listed)
    )


def shared_stash_text(name, listed):
    return (
        "`%s` is blocked in this worktree. All worktrees of %s share one stash list, and the command can delete "
        "the stash of another session. Use a temporary commit on your branch, or `git stash apply`, which keeps the "
        "stash. When this command must run here, ask the operator to run it." % (name, listed)
    )


def denial(name, call, protected):
    listed = top_match(call, protected)
    if listed:
        return blocked_text(name, listed)
    listed = shared_stash_match(name, call, protected)
    if listed:
        return shared_stash_text(name, listed)
    return None


def reason(command, cwd, protected):
    try:
        calls = shell_git.git_calls(command, cwd, os.environ)
    except ValueError:
        return UNCLEAR if may_be_protected(command, None, None, cwd, protected) else None
    for call in calls:
        name = shared_checkout.loses_work(
            call.args, lambda word, call=call: is_path(word, call, protected))
        if not name:
            continue
        folder = call_folder(call)
        if not call_folder_known(call, folder):
            if may_be_protected(command, call, name, cwd, protected):
                return UNCLEAR
            continue
        if os.path.exists(folder):
            text = denial(name, call, protected)
            if text:
                return text
            continue
        if not WORKTREE_ADD.search(command):
            parent = existing_parent(folder)
            text = parent and denial(name, shell_git.GitCall(parent, (), call.env, ()), protected)
            if text:
                return text
        if not call.options and not CREATOR.search(command) and stands_in_protected(name, cwd, protected):
            return UNCLEAR
    return None


def first_loss_name(command, cwd):
    try:
        calls = shell_git.git_calls(command, cwd, os.environ)
    except ValueError:
        return None
    for call in calls:
        name = shared_checkout.loses_work(call.args, lambda word, call=call: is_path(word, call, ()))
        if name:
            return name
    return None


def deny(text):
    out = {"hookEventName": "PreToolUse", "permissionDecision": "deny",
           "permissionDecisionReason": "tl-relay: " + text}
    json.dump({"hookSpecificOutput": out}, sys.stdout)


def main():
    payload = json.load(sys.stdin)
    if not os.environ.get("TL_RELAY_HOME"):
        return
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str) or not is_risky(command):
        return
    cwd = payload.get("cwd")
    try:
        protected = config.protected_checkouts(config.load(config.default_repo(), config.default_home()))
    except config.ConfigError as exc:
        name = first_loss_name(command, cwd)
        if name:
            deny("The list of shared checkouts cannot be read, so `%s` is blocked. %s" % (name, exc))
        return
    if protected:
        text = reason(command, cwd, protected)
        if text:
            deny(text)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
