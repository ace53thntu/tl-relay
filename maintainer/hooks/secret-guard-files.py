import json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "skills", "run-plan", "scripts"))

GREP_REASON = "Grep can read protected files and the sandbox does not cover it; use grep in the shell"


def deny(reason):
    sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                                         "permissionDecisionReason": "secret guard: " + reason}}))
    sys.stdout.flush()


def inside(path, directory):
    return (path.lower() + "/").startswith(directory.lower().rstrip("/") + "/")


def refusal(guard, path, home, settings):
    real = os.path.realpath(path)
    if os.environ.get("TL_RELAY_GUARD_NO_TEMP") != "1" and any(inside(real, root) for root in guard.temp_roots(os.environ)):
        return None
    homes = {home, os.path.realpath(home)}
    spellings = list(dict.fromkeys((path, real)))
    protected = any(guard.is_protected(spelling, base) for spelling in spellings for base in homes)
    if not protected:
        protected = any(inside(real, target) for base in homes for target in guard.protected_link_targets(base))
    if not protected:
        return None
    if os.path.basename(path).lower() == ".npmrc" or os.path.basename(real).lower() == ".npmrc":
        if guard.npmrc_is_safe(real):
            return None
    root = guard.git_root(path)
    if root is not None and real in guard.readable_files([root], home, settings):
        return None
    return path + ": protected file, the file tools cannot open it"


def record(tl_home, tool, path):
    from datetime import datetime

    directory = os.path.join(tl_home, "secret-guard")
    os.makedirs(directory, exist_ok=True)
    entry = {"time": datetime.now().astimezone().isoformat(timespec="seconds"), "tool": tool, "path": path}
    fd = os.open(os.path.join(directory, "files.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")


def run():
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
        reason = refusal(secret_guard, os.path.normpath(os.path.join(cwd, shown)), home, settings)
    if reason is None:
        return
    if mode == "log":
        record(tl_home, tool, shown)
    else:
        deny(reason)


try:
    run()
except BaseException as exc:
    deny(str(exc) if exc.__class__.__name__ == "GuardError" else "file hook failed: " + exc.__class__.__name__)
sys.exit(0)
