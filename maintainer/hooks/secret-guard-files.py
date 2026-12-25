import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "run-plan", "scripts"))

GREP_REASON = "Grep can read protected files and the sandbox does not cover it; use grep in the shell"
JAVASCRIPT_BLANKS = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
                     "\u2028\u2029\u202f\u205f\u3000\ufeff")
CONTROL_BLANKS = "\x1c\x1d\x1e\x1f\x85"


def deny(reason):
    import json

    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                         "permissionDecisionReason": "secret guard: " + reason}}))
    sys.stdout.flush()


def warn(message):
    try:
        sys.stderr.write("secret guard: " + message + "\n")
        sys.stderr.flush()
    except BaseException:
        pass


def inside(path, directory):
    return (path.casefold() + "/").startswith(directory.casefold().rstrip("/") + "/")


def names_settings(guard, path, tl_home):
    own = {spelling.casefold() for spelling in guard.spellings(os.path.join(tl_home, guard.SETTINGS_FILE))}
    return any(spelling.casefold() in own for spelling in guard.spellings(path))


def refusal(guard, path, home, settings):
    real = guard.real_path(path)
    path = guard.without_data_volume(path)
    home = guard.without_data_volume(home)
    if os.environ.get("TL_RELAY_GUARD_NO_TEMP") != "1" and any(inside(real, root) for root in guard.temp_roots(os.environ)):
        return None
    homes = {home, guard.real_path(home)}
    targets = guard.protected_link_targets(home)
    spellings = list(dict.fromkeys((path, real)))

    def protected_by_location(candidate):
        return any(guard.is_protected(candidate, base) for base in homes) or any(inside(candidate, target) for target in targets)

    if not any(protected_by_location(spelling) for spelling in spellings):
        return None
    if (guard._matches(os.path.basename(real).casefold(), guard.PROTECTED_NAMES)
            and not guard.is_protected(real, guard.real_path(home)) and not any(inside(real, target) for target in targets)):
        return None
    if os.path.basename(real).casefold() == ".npmrc" and guard.npmrc_is_safe(real):
        return None
    if os.path.basename(path).casefold() == ".npmrc" and guard.npmrc_is_safe(real) and not protected_by_location(real):
        return None
    root = guard.git_root(path)
    if root is not None and real in guard.readable_files([root], home, settings):
        return None
    return path + ": protected file, the file tools cannot open it"


def judge(guard, tool, spelling, cwd, home, tl_home, settings):
    spelled = home.rstrip("/") + spelling[1:] if spelling == "~" or spelling.startswith("~/") else spelling
    joined = os.path.join(cwd, spelled)
    path = os.path.normpath(joined)
    if any(("/" + name.lstrip("/")).startswith(guard.ALIAS_ROOTS) for name in (joined, path, guard.real_path(path))):
        return path + ": an alias path can hide a protected file, use the ordinary path"
    if tool != "Read" and tl_home and names_settings(guard, path, tl_home):
        return path + ": the operator edits the secret guard settings outside Claude Code"
    return refusal(guard, path, home, settings)


def record(tl_home, tool, path):
    import json
    from datetime import datetime

    directory = os.path.join(tl_home, "secret-guard")
    os.makedirs(directory, exist_ok=True)
    entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "tool": tool, "path": path}
    fd = os.open(os.path.join(directory, "files.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def run():
    import json
    import secret_guard

    payload = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    tool = payload.get("tool_name", "")
    given = payload.get("tool_input") or {}
    mode = os.environ.get("TL_RELAY_GUARD_MODE", "deny")
    if mode not in ("deny", "log"):
        raise secret_guard.GuardError("TL_RELAY_GUARD_MODE must be deny or log")
    home = os.environ.get("HOME", "")
    if not home or not secret_guard.real_path(home).strip("/"):
        raise secret_guard.GuardError("home directory is not known")
    tl_home = os.environ.get("TL_RELAY_HOME")
    if mode == "log" and not tl_home:
        raise secret_guard.GuardError("TL_RELAY_HOME is not set")
    settings = secret_guard.load_settings(tl_home)
    cwd = payload.get("cwd") or os.getcwd()
    if tool == "Grep":
        reason, shown = GREP_REASON, given.get("path", "")
    else:
        shown = given.get("file_path") or given.get("notebook_path") or ""
        if not isinstance(shown, str) or not shown:
            raise secret_guard.GuardError("no file path in the tool input")
        readings = (shown, shown.strip(JAVASCRIPT_BLANKS), shown.strip(JAVASCRIPT_BLANKS + CONTROL_BLANKS))
        for spelling in dict.fromkeys(readings):
            reason = judge(secret_guard, tool, spelling, cwd, home, tl_home, settings)
            if reason is not None:
                break
    if reason is None:
        return
    if mode == "log":
        try:
            record(tl_home, tool, shown)
        except Exception as exc:
            warn("cannot write the log: " + exc.__class__.__name__)
    else:
        deny(reason)


try:
    run()
except BaseException as exc:
    try:
        deny(str(exc) if exc.__class__.__name__ == "GuardError" else "file hook failed: " + exc.__class__.__name__)
    except BaseException:
        os._exit(2)
os._exit(0)
