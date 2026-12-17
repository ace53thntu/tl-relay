#!/usr/bin/python3 -IS
import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "run-plan", "scripts"))

ASSIGNMENT = r"^[A-Za-z_][A-Za-z0-9_]*="
MAX_PROGRAM_WORDS = 3


def choose_shell(text):
    if os.environ.get("CLAUDE_CODE_SHELL"):
        return os.environ["CLAUDE_CODE_SHELL"]
    if "snapshot-bash-" in text:
        return "/bin/bash"
    if "snapshot-zsh-" in text:
        return "/bin/zsh"
    return "/bin/sh"


def program_name(command):
    import re, shlex

    try:
        words = shlex.split(command)
    except ValueError:
        words = command.split()
    while words:
        if words[0] == "cd" and len(words) > 2 and words[2] == "&&":
            words = words[3:]
        elif re.match(ASSIGNMENT, words[0]):
            words = words[1:]
        else:
            break
    if not words:
        return ""
    kept = [words[0].rsplit("/", 1)[-1]]
    for word in words[1:MAX_PROGRAM_WORDS]:
        if word.startswith("-") or any(char in word for char in "/=."):
            break
        kept.append(word)
    return " ".join(kept)


def record(tl_home, tag, command, cwd):
    import json
    from datetime import datetime

    directory = os.path.join(tl_home, "secret-guard")
    os.makedirs(directory, exist_ok=True)
    entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "tag": tag,
             "program": program_name(command), "cwd": cwd}
    fd = os.open(os.path.join(directory, "commands.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def run(argv):
    import secret_guard
    import secret_guard_commands

    if len(argv) != 2:
        raise secret_guard.GuardError("expected one argument, the shell command text")
    text = argv[1]
    mode = os.environ.get("TL_RELAY_GUARD_MODE", "deny")
    if mode not in ("deny", "log"):
        raise secret_guard.GuardError("TL_RELAY_GUARD_MODE must be deny or log")
    if not secret_guard.supported():
        raise secret_guard.GuardError("sandbox-exec is not available")
    home = os.environ.get("HOME", "")
    if not home:
        raise secret_guard.GuardError("home directory is not known")
    tl_home = os.environ.get("TL_RELAY_HOME")
    if mode == "log" and not tl_home:
        raise secret_guard.GuardError("TL_RELAY_HOME is not set")
    cwd = os.getcwd()
    settings = secret_guard.load_settings(tl_home)
    command = secret_guard_commands.extract_command(text)
    readable = []
    opened = ()
    delete = False
    if command is not None:
        roots = secret_guard_commands.target_roots(command, cwd)
        readable = secret_guard.readable_files(roots, home, settings)
        granted = secret_guard_commands.grant(command, cwd, home, settings)
        opened, delete = granted.opened, granted.delete
    temp = [] if os.environ.get("TL_RELAY_GUARD_NO_TEMP") == "1" else secret_guard.temp_roots(os.environ)
    tag = "tlr-" + os.urandom(8).hex() if mode == "log" else None
    profile = secret_guard.build_profile(home, readable=readable, opened=opened, delete=delete, temp=temp,
                                         log_tag=tag)
    env = dict(os.environ)
    if mode == "deny" and "npm_config_userconfig" not in env and home.rstrip("/") + "/.npmrc" not in opened:
        env["npm_config_userconfig"] = "/dev/null"
    if tag is not None:
        record(tl_home, tag, text if command is None else command, cwd)
    shell = choose_shell(text)
    os.execve(secret_guard.SANDBOX_EXEC, secret_guard.wrap([shell, "-c", text], profile), env)


try:
    run(sys.argv)
except BaseException as exc:
    reason = str(exc) if exc.__class__.__name__ == "GuardError" else exc.__class__.__name__
    sys.stderr.write("secret guard: " + reason + "\n")
    sys.exit(2)
