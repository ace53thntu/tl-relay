import os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "run-plan", "scripts"))

GREP_REASON = "Grep can read protected files and the sandbox does not cover it; use grep in the shell"
DATA_VOLUME = "/system/volumes/data"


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


def without_data_volume(path):
    if path.casefold() == DATA_VOLUME:
        return "/"
    if path.casefold().startswith(DATA_VOLUME + "/"):
        return path[len(DATA_VOLUME):]
    return path


def refusal(guard, path, home, settings):
    path = without_data_volume(path)
    real = without_data_volume(os.path.realpath(path))
    if os.environ.get("TL_RELAY_GUARD_NO_TEMP") != "1" and any(inside(real, root) for root in guard.temp_roots(os.environ)):
        return None
    raw_homes = {home, os.path.realpath(home)}
    homes = {without_data_volume(base) for base in raw_homes}
    targets = {without_data_volume(target) for base in raw_homes | homes for target in guard.protected_link_targets(base)}
    spellings = list(dict.fromkeys((path, real)))

    def protected_by_location(candidate):
        return any(guard.is_protected(candidate, base) for base in homes) or any(inside(candidate, target) for target in targets)

    if not any(protected_by_location(spelling) for spelling in spellings):
        return None
    if os.path.basename(real).casefold() == ".npmrc" and guard.npmrc_is_safe(real):
        return None
    if os.path.basename(path).casefold() == ".npmrc" and guard.npmrc_is_safe(real) and not protected_by_location(real):
        return None
    root = guard.git_root(path)
    if root is not None and real in guard.readable_files([root], home, settings):
        return None
    return path + ": protected file, the file tools cannot open it"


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

    payload = json.load(sys.stdin)
    tool = payload.get("tool_name", "")
    given = payload.get("tool_input") or {}
    mode = os.environ.get("TL_RELAY_GUARD_MODE", "deny")
    if mode not in ("deny", "log"):
        raise secret_guard.GuardError("TL_RELAY_GUARD_MODE must be deny or log")
    home = os.environ.get("HOME", "")
    if not home or not os.path.realpath(home).strip("/"):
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
        spelled = home.rstrip("/") + shown[1:] if shown == "~" or shown.startswith("~/") else shown
        reason = refusal(secret_guard, os.path.normpath(os.path.join(cwd, spelled)), home, settings)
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
