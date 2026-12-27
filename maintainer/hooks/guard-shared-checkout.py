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

RISKY = re.compile(r"\bgit\b.*(?:\b(?:stash|restore|checkout|switch|reset|clean|commit)\b|--autostash)", re.S)
CREATOR = re.compile(r"\b(?:worktree\s+add|mkdir|mktemp|clone|init|cp)\b")
WORKTREE_ADD = re.compile(r"\bworktree\s+add\b")
WORD_SPLIT = re.compile(r'''[\s'"`;&|()<>=]+''')
UNCLEAR = (
    "The folder of this git command is not clear, and it may be a checkout that several sessions share. "
    "Write the folder as an absolute path in `git -C <path>`, or split the command into simpler ones, then run it again."
)

def ask_git(call, *args):
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    env.update(call.env)
    folder = call.cwd if call.cwd and os.path.isdir(call.cwd) else "/"
    try:
        return subprocess.run(["git", *call.options, *args], cwd=folder, env=env,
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
    return any(is_within(real, os.path.realpath(path)) for path in protected)

def rev_parse_match(result, protected):
    if result is None or result.returncode != 0 or not result.stdout.strip():
        return None
    real = os.path.realpath(result.stdout.strip())
    return next((path for path in protected if os.path.realpath(path) == real), None)

def top_match(call, protected):
    return rev_parse_match(ask_git(call, "rev-parse", "--show-toplevel"), protected)

def payload_top_is_protected(cwd, protected):
    if not isinstance(cwd, str) or not os.path.isdir(cwd):
        return False
    return top_match(shell_git.GitCall(cwd, (), {}, ()), protected) is not None

def tracked_file(call, word):
    verify = ask_git(call, "rev-parse", "--verify", "--quiet", word + "^{commit}")
    if verify is None or verify.returncode == 0:
        return False
    listed = ask_git(call, "ls-files", "--error-unmatch", "--", word)
    return listed is not None and listed.returncode == 0

def is_path(word, call, protected):
    if word == "-":
        return False
    if shell_git.unknown(word):
        return True
    folder = call_folder(call)
    if folder is not None and call_folder_known(call, folder) and os.path.exists(folder):
        return tracked_file(call, word)
    return any(tracked_file(shell_git.GitCall(path, (), {}, ()), word) for path in protected)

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

def word_reaches(word, origin, protected):
    if not word:
        return False
    text = os.path.expanduser(word) if word.startswith("~") else word
    if not os.path.isabs(text):
        if origin is None or origin_inside(origin, protected):
            return False
        text = os.path.join(origin, text)
    real = os.path.realpath(text)
    return any(is_within(real, os.path.realpath(path)) for path in protected)

def raw_words_reach(command, cwd, protected):
    return any(word and word_reaches(word, cwd, protected) for word in WORD_SPLIT.split(command))

def brace_expand(text):
    match = re.search(r"\{([^{}]*)\}", text)
    if not match or "," not in match.group(1):
        return [text]
    expanded = []
    for option in match.group(1).split(","):
        expanded.extend(brace_expand(text[:match.start()] + option + text[match.end():]))
    return expanded

def word_candidates(word):
    candidates = []
    for base in [word] + brace_expand(word):
        for text in [base] + base.split():
            if text and text not in candidates:
                candidates.append(text)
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

def candidate_reaches(candidate, origin, protected):
    if not candidate:
        return False
    text = os.path.expanduser(candidate) if candidate.startswith("~") else candidate
    if not os.path.isabs(text):
        if origin is None or origin_inside(origin, protected):
            return False
        text = os.path.join(origin, text)
    full = os.path.normpath(text)
    if any(char in full for char in "*?["):
        return pattern_reaches(full, protected)
    real = os.path.realpath(full)
    return any(is_within(real, os.path.realpath(path)) for path in protected)

def named_words_reach(entries, cwd, protected):
    for folder, word in entries:
        origin = folder if folder is not None else cwd
        if any(candidate_reaches(candidate, origin, protected) for candidate in word_candidates(word)):
            return True
    return False

def absolute_start(value):
    if value.startswith(("$", "`", "{")):
        return None
    cut = next((i for i, char in enumerate(value) if char in "$`*?[{"), len(value))
    slash = value.rfind("/", 0, cut)
    if slash < 0:
        return None
    start = value[:slash] or "/"
    return start if os.path.isabs(start) else None

def call_outside_protected(call, protected):
    if call.env or len(call.options) != 2 or call.options[0] != "-C":
        return False
    start = absolute_start(call.options[1])
    if start is None:
        return False
    real = os.path.realpath(start)
    return not any(is_within(real, os.path.realpath(path)) or is_within(os.path.realpath(path), real)
                   for path in protected)

def may_be_protected(command, call, cwd, protected):
    if call is not None and call_outside_protected(call, protected):
        return False
    if payload_top_is_protected(cwd, protected) or text_holds_protected(command, protected):
        return True
    if raw_words_reach(command, cwd, protected):
        return True
    try:
        entries = shell_git.named_paths(command, cwd, os.environ)
    except ValueError:
        return False
    return named_words_reach(entries, cwd, protected)

def blocked_text(name, listed):
    return (
        "`%s` is blocked in %s. Several sessions share this checkout, and the command can lose the "
        "uncommitted work of another one. Copy your files to a worktree and commit them there. "
        "`git pull --ff-only` still works here. When this command must run here, ask the operator to run it."
        % (name, listed)
    )

def reason(command, cwd, protected):
    try:
        calls = shell_git.git_calls(command, cwd, os.environ)
    except ValueError:
        return UNCLEAR if may_be_protected(command, None, cwd, protected) else None
    for call in calls:
        name = shared_checkout.loses_work(
            call.args, lambda word, call=call: is_path(word, call, protected))
        if not name:
            continue
        folder = call_folder(call)
        if not call_folder_known(call, folder):
            if may_be_protected(command, call, cwd, protected):
                return UNCLEAR
            continue
        if os.path.exists(folder):
            listed = top_match(call, protected)
            if listed:
                return blocked_text(name, listed)
            continue
        if not WORKTREE_ADD.search(command):
            parent = existing_parent(folder)
            listed = parent and top_match(shell_git.GitCall(parent, (), call.env, ()), protected)
            if listed:
                return blocked_text(name, listed)
        if not call.options and not CREATOR.search(command) and payload_top_is_protected(cwd, protected):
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
    if not isinstance(command, str) or not RISKY.search(command):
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
