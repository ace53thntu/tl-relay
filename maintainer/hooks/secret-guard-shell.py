#!/bin/sh
"export" "TLR_P_SDKROOT=${SDKROOT+1}" "TLR_V_SDKROOT=${SDKROOT}" "TLR_P_CPATH=${CPATH+1}" "TLR_V_CPATH=${CPATH}" "TLR_P_LIBRARY_PATH=${LIBRARY_PATH+1}" "TLR_V_LIBRARY_PATH=${LIBRARY_PATH}" "TLR_P_MANPATH=${MANPATH+1}" "TLR_V_MANPATH=${MANPATH}"
"exec" "/usr/bin/python3" "-IS" "$0" "$@"
import os, signal, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "run-plan", "scripts"))

LAUNCHER_VARS = ('SDKROOT', 'CPATH', 'LIBRARY_PATH', 'MANPATH')
ASSIGNMENT = r"[A-Za-z_][A-Za-z0-9_]*="
PLAIN_PROGRAM = r"[A-Za-z0-9_.+-]+"
PLAIN_WORD = r"[A-Za-z][A-Za-z0-9_-]*"
SUBCOMMAND_TOOLS = ("git", "gh", "npm", "pnpm", "yarn", "npx", "docker", "kubectl", "helm", "aws", "az", "terraform",
                    "cargo", "go", "brew", "vault")
MAX_PROGRAM_WORDS = 3
UNPARSED = "unparsed"


def restore_caller_environment():
    for name in LAUNCHER_VARS:
        present = os.environ.pop("TLR_P_" + name, "")
        value = os.environ.pop("TLR_V_" + name, "")
        if present:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)


def choose_shell(text):
    if os.environ.get("CLAUDE_CODE_SHELL"):
        return os.environ["CLAUDE_CODE_SHELL"]
    words = text.split(None, 2)
    snapshot = words[1] if len(words) > 1 and words[0] == "source" else ""
    if "snapshot-bash-" in snapshot:
        return "/bin/bash"
    if "snapshot-zsh-" in snapshot:
        return "/bin/zsh"
    return "/bin/sh"


def word_end(text, index):
    paren = 0
    while index < len(text):
        char = text[index]
        if char == "\\":
            index += 2
        elif char in "'\"`":
            close = index + 1
            while close < len(text) and text[close] != char:
                close += 2 if text[close] == "\\" and char != "'" else 1
            if close >= len(text):
                return None
            index = close + 1
        elif char == "$" and text[index + 1:index + 2] == "(":
            paren += 1
            index += 2
        elif paren and char == ")":
            paren -= 1
            index += 1
        elif not paren and char in " \t\n;&|<>()":
            break
        else:
            index += 1
    return None if paren or index > len(text) else index


def skip_blanks(text, index):
    while index < len(text) and text[index] in " \t":
        index += 1
    return index


def program_name(command):
    import re

    index = skip_blanks(command, 0)
    while True:
        assignment = re.match(ASSIGNMENT, command[index:])
        if assignment:
            end = word_end(command, index + assignment.end())
            if end is None:
                return UNPARSED
            index = skip_blanks(command, end)
            continue
        if re.match(r"cd\s", command[index:]):
            end = word_end(command, skip_blanks(command, index + 2))
            if end is None:
                return UNPARSED
            after = skip_blanks(command, end)
            if command.startswith("&&", after):
                index = skip_blanks(command, after + 2)
                continue
        break
    end = word_end(command, index)
    if end is None:
        return UNPARSED
    first = command[index:end]
    if not first:
        return ""
    if not re.fullmatch(PLAIN_PROGRAM + "|/" + PLAIN_PROGRAM + "(/" + PLAIN_PROGRAM + ")*", first):
        return UNPARSED
    kept = [first.rsplit("/", 1)[-1]]
    index = skip_blanks(command, end)
    while kept[0] in SUBCOMMAND_TOOLS and len(kept) < MAX_PROGRAM_WORDS:
        end = word_end(command, index)
        word = command[index:end] if end is not None else ""
        if not re.fullmatch(PLAIN_WORD, word):
            break
        kept.append(word)
        index = skip_blanks(command, end)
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


def warn(message):
    try:
        sys.stderr.write("secret guard: " + message + "\n")
        sys.stderr.flush()
    except BaseException:
        pass


def opens_home_npmrc(opened, home):
    import fnmatch

    target = home.rstrip("/") + "/.npmrc"
    return any(fnmatch.fnmatchcase(target, pattern) for pattern in opened)


def run(argv):
    restore_caller_environment()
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
    names = ("npm_config_userconfig", "NPM_CONFIG_USERCONFIG")
    if opens_home_npmrc(opened, home):
        for name in names:
            if env.get(name) == "/dev/null":
                del env[name]
    elif mode == "deny" and not any(name in env for name in names):
        env["npm_config_userconfig"] = "/dev/null"
    if tag is not None:
        try:
            record(tl_home, tag, text if command is None else command, cwd)
        except Exception as exc:
            warn("cannot write the log: " + exc.__class__.__name__)
    shell = choose_shell(text)
    if not (os.path.isfile(shell) and os.access(shell, os.X_OK)):
        raise secret_guard.GuardError(shell + ": not an executable file")
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    os.execve(secret_guard.SANDBOX_EXEC, secret_guard.wrap([shell, "-c", text], profile), env)


try:
    run(sys.argv)
except BaseException as exc:
    warn(str(exc) if exc.__class__.__name__ == "GuardError" else exc.__class__.__name__)
    os._exit(2)
