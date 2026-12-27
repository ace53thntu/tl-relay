#!/bin/sh -p
"export" "TLR_P_DEVELOPER_DIR=${DEVELOPER_DIR+1}" "TLR_V_DEVELOPER_DIR=${DEVELOPER_DIR}" "TLR_P_SDKROOT=${SDKROOT+1}" "TLR_V_SDKROOT=${SDKROOT}" "TLR_P_CPATH=${CPATH+1}" "TLR_V_CPATH=${CPATH}" "TLR_P_LIBRARY_PATH=${LIBRARY_PATH+1}" "TLR_V_LIBRARY_PATH=${LIBRARY_PATH}" "TLR_P_MANPATH=${MANPATH+1}" "TLR_V_MANPATH=${MANPATH}" "TLR_P_LC_CTYPE=${LC_CTYPE+1}" "TLR_V_LC_CTYPE=${LC_CTYPE}" "TLR_P___CF_USER_TEXT_ENCODING=${__CF_USER_TEXT_ENCODING+1}" "TLR_V___CF_USER_TEXT_ENCODING=${__CF_USER_TEXT_ENCODING}"
"unset" "DEVELOPER_DIR" "SDKROOT" "CPATH" "LIBRARY_PATH" "MANPATH"
"exec" "/usr/bin/python3" "-IS" "$0" "$@"
import os, signal, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "run-plan", "scripts"))

CHANGED_VARS = ("DEVELOPER_DIR", "SDKROOT", "CPATH", "LIBRARY_PATH", "MANPATH", "LC_CTYPE", "__CF_USER_TEXT_ENCODING")
BLANK = r"[ \t]"
VALUE = r"""(?:[^\s;&|<>()$`\\'"\[]|\$(?=[A-Za-z_])|'[^']*'|"(?:[^"$`\\\[]|\$(?=[A-Za-z_]))*")*"""
ASSIGNMENT = r"[A-Za-z_][A-Za-z0-9_]*=" + VALUE + BLANK + "+"
CHANGE_DIRECTORY = "cd" + BLANK + "+" + VALUE + BLANK + "*&&" + BLANK + "*"
WORD = r"[^\s;&|<>()]*"
UNPARSED = "unparsed"


def restore_caller_environment():
    for name in CHANGED_VARS:
        present = os.environ.pop("TLR_P_" + name, "")
        value = os.environ.pop("TLR_V_" + name, "")
        if present:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)
    os.environ.pop("SHELLOPTS", None)


def choose_shell(text):
    shell = os.environ.get("CLAUDE_CODE_SHELL")
    if shell:
        if "/" in shell:
            return shell
        import shutil

        return shutil.which(shell) or shell
    import shlex
    import secret_guard_commands

    words = shlex.shlex(secret_guard_commands.skip_bash_check(text), posix=True)
    words.whitespace_split = True
    words.commenters = ""
    try:
        first, snapshot = words.get_token(), words.get_token() or ""
    except ValueError:
        first = snapshot = ""
    if first != "source":
        return "/bin/sh"
    if "snapshot-bash-" in snapshot:
        return "/bin/bash"
    if "snapshot-zsh-" in snapshot:
        return "/bin/zsh"
    return "/bin/sh"


def program_name(command, permitted_prefix):
    import re
    from secret_guard_shape import PLAIN_PROGRAM, PLAIN_WORD, SUBCOMMAND_TOOLS

    command = command.lstrip(" \t\n")
    prefix = permitted_prefix.match(command)
    while prefix:
        index = prefix.end()
        prefix = re.compile(ASSIGNMENT + "|" + CHANGE_DIRECTORY).match(command, index)
    first = re.compile(WORD).match(command, index)
    if not re.fullmatch(PLAIN_PROGRAM, first.group()) or command[first.end():first.end() + 1] in ("(", ")"):
        return UNPARSED
    program = first.group().rsplit("/", 1)[-1]
    second = re.compile(BLANK + "+(" + WORD + ")").match(command, first.end())
    if program in SUBCOMMAND_TOOLS and second and re.fullmatch(PLAIN_WORD, second.group(1)):
        return program + " " + second.group(1)
    return program


def safe_shape(command):
    try:
        from secret_guard_shape import command_shape

        return command_shape(command)
    except Exception:
        return "…"


def record(tl_home, tag, program, shape, cwd):
    import json
    from datetime import datetime

    directory = os.path.join(tl_home, "secret-guard")
    os.makedirs(directory, exist_ok=True)
    entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "tag": tag,
             "program": program, "shape": shape, "cwd": cwd}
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


def shell_command(text):
    shell = choose_shell(text)
    if not (os.path.isfile(shell) and os.access(shell, os.X_OK)):
        import secret_guard

        raise secret_guard.GuardError(shell + ": not an executable file")
    return [shell, "-c", text]


def start(cmd, env):
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
    os.execve(cmd[0], cmd, env)


def run(argv):
    restore_caller_environment()
    developer_dir = os.environ.pop("DEVELOPER_DIR", None)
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
    if not text.startswith("source ") and secret_guard_commands.is_file_hook(text):
        start(shell_command(text), dict(os.environ))
    command = secret_guard_commands.extract_command(text)
    home_npmrc = secret_guard.safe_home_npmrc(home)
    readable = home_npmrc + secret_guard.safe_home_docker_config(home)
    opened = ()
    delete = False
    if command is not None:
        roots = secret_guard_commands.target_roots(command, cwd)
        readable += secret_guard.readable_files(roots, home, settings)
        granted = secret_guard_commands.grant(command, cwd, home, settings)
        opened, delete = granted.opened, granted.delete
    temp = [] if os.environ.get("TL_RELAY_GUARD_NO_TEMP") == "1" else secret_guard.temp_roots(os.environ)
    tag = "tlr-" + os.urandom(8).hex() if mode == "log" else None
    settings_path = os.path.join(tl_home, secret_guard.SETTINGS_FILE) if tl_home else None
    profile = secret_guard.build_profile(home, readable=readable, opened=opened, delete=delete, temp=temp,
                                         log_tag=tag, settings_path=settings_path)
    env = dict(os.environ)
    if developer_dir is not None:
        env["DEVELOPER_DIR"] = developer_dir
    names = ("npm_config_userconfig", "NPM_CONFIG_USERCONFIG")
    if home_npmrc or opens_home_npmrc(opened, home):
        for name in names:
            if env.get(name) == "/dev/null":
                del env[name]
    elif mode == "deny" and not any(name in env for name in names):
        env["npm_config_userconfig"] = "/dev/null"
    if tag is not None:
        try:
            logged_text = text if command is None else command
            program = program_name(logged_text, secret_guard_commands.LEADING)
            record(tl_home, tag, program, safe_shape(logged_text), cwd)
        except Exception as exc:
            warn("cannot write the log: " + exc.__class__.__name__)
    start(secret_guard.wrap(shell_command(text), profile), env)


try:
    run(sys.argv)
except BaseException as exc:
    warn(str(exc) if exc.__class__.__name__ == "GuardError" else exc.__class__.__name__)
    os._exit(2)
