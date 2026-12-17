import fnmatch, json, os, re, subprocess, sys
from typing import List, Mapping, NamedTuple, Optional, Sequence, Tuple

REPO_GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")
SETTINGS_FILE = "secret-guard.json"
PROTECTED_NAMES = (".env", ".env.*", "*.key", "*.pem", "*.p8", "*.p12", "*.jks", "*.keystore", ".npmrc")
READABLE_NAMES = (".env.*.example", ".env.*.sample", ".env.*.template", ".env.example", ".env.sample",
                  ".env.template", "cert.pem", "cacert.pem", "*bundle.pem", "debug*.keystore")
PROTECTED_HOME_PATHS = (".ssh", ".aws", ".netrc", ".docker/config.json", ".config/gh/hosts.yml")
READABLE_HOME_PATHS = (".ssh/config", ".ssh/known_hosts", ".ssh/*.pub")
PACKAGE_DIR_MARKERS = ("/node_modules/", "/.pnpm-store/", "/pnpm/store/", "/.yarn/", "/.npm/")
PACKAGE_DIR_NAMES = ("*.pem", "*.key")
NPMRC_SECRET_KEY = re.compile(r"(?<![A-Za-z0-9])_(?:auth|authToken|password)[\"']?\s*=\s*(.*?)\s*$", re.IGNORECASE)
NPMRC_URL_USER = re.compile(r"//([^/\s]*)@")
PRIVATE_KEY_MARK = "-----BEGIN"
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
GUARDED_OPS = "file-read-data file-write-unlink file-link"
UNSANDBOXED_PROGRAMS = ("/bin/ps", "/usr/bin/top", "/usr/bin/log", "/usr/bin/sandbox-exec")
UNSANDBOXED_NAMES = ("Google Chrome", "Google Chrome for Testing", "Chromium", "chrome-headless-shell")
CANARY_FILES = {"secret-guard/canary/.env": "TL_RELAY_CANARY\n", "secret-guard/canary/control.txt": "control\n"}
NPMRC_PLACEHOLDER = re.compile(r"""^(["']?)\$\{[A-Za-z_][A-Za-z0-9_]*\}\1$""")


class GuardError(Exception):
    pass


class Settings(NamedTuple):
    exceptions: Tuple[Tuple[Tuple[str, ...], Tuple[str, ...]], ...]
    not_secret: dict[str, tuple[str, ...]]


def _fail(path: str, reason: str) -> GuardError:
    return GuardError(f"{path}: {reason}")


def _string_list(value, path: str, what: str) -> Tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise _fail(path, f"{what} must be a list of strings")
    return tuple(value)


def load_settings(tl_home: Optional[str]) -> Settings:
    empty = Settings((), {})
    if not tl_home:
        return empty
    path = os.path.join(tl_home, SETTINGS_FILE)
    if not os.path.exists(path):
        return empty
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise _fail(path, f"cannot read: {type(exc).__name__}")
    if not isinstance(data, dict):
        raise _fail(path, "top level must be an object")
    unknown = sorted(set(data) - {"exceptions", "not_secret"})
    if unknown:
        raise _fail(path, "unknown top-level key")
    exceptions = []
    raw_exceptions = data.get("exceptions", [])
    if not isinstance(raw_exceptions, list):
        raise _fail(path, "exceptions must be a list")
    for entry in raw_exceptions:
        if not isinstance(entry, dict) or set(entry) != {"command", "opens"}:
            raise _fail(path, "each exception needs exactly command and opens")
        command = entry["command"]
        words = tuple(command.split()) if isinstance(command, str) else ()
        if not words:
            raise _fail(path, "command must be a non-empty string")
        exceptions.append((words, _string_list(entry["opens"], path, "opens")))
    raw_not_secret = data.get("not_secret", {})
    if not isinstance(raw_not_secret, dict):
        raise _fail(path, "not_secret must be an object")
    not_secret = {str(name): _string_list(globs, path, "not_secret globs") for name, globs in raw_not_secret.items()}
    return Settings(tuple(exceptions), not_secret)


def _matches(name: str, patterns: Sequence[str]) -> bool:
    return any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns)


def is_protected(path: str, home: str) -> bool:
    lowered = path.lower()
    home_prefix = home.lower().rstrip("/") + "/"
    if lowered.startswith(home_prefix):
        relative = lowered[len(home_prefix):].rstrip("/")
        if not _matches(relative, READABLE_HOME_PATHS):
            for entry in PROTECTED_HOME_PATHS:
                if relative == entry or relative.startswith(entry + "/"):
                    return True
    name = lowered.rsplit("/", 1)[-1]
    if _matches(name, READABLE_NAMES):
        return False
    if any(marker in lowered for marker in PACKAGE_DIR_MARKERS) and _matches(name, PACKAGE_DIR_NAMES):
        return False
    return _matches(name, PROTECTED_NAMES)


def npmrc_is_safe(path: str) -> bool:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError:
        return False
    if PRIVATE_KEY_MARK in text:
        return False
    for line in text.splitlines():
        match = NPMRC_SECRET_KEY.search(line)
        if match and not NPMRC_PLACEHOLDER.match(match.group(1)):
            return False
        for user in NPMRC_URL_USER.findall(line):
            if not all(NPMRC_PLACEHOLDER.match(piece) for piece in user.split(":")):
                return False
    return True


def _git(root: str, *args: str) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in REPO_GIT_VARS}
    return subprocess.run(["git", "-C", root, *args], capture_output=True, env=env)


def git_root(path: str) -> Optional[str]:
    directory = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(directory):
        return None
    result = _git(directory, "rev-parse", "--show-toplevel")
    top = result.stdout.decode("utf-8", "replace").strip()
    if result.returncode != 0 or not top:
        return None
    return os.path.realpath(top)


def _repo_name(root: str) -> str:
    result = _git(root, "config", "--get-all", "remote.origin.url")
    values = [line.strip() for line in result.stdout.decode("utf-8", "replace").splitlines()]
    last_reset = max((i for i, value in enumerate(values) if not value), default=-1)
    url = next(iter(values[last_reset + 1:]), "")
    if result.returncode != 0 or not url:
        return ""
    name = re.split(r"[/:]", url.rstrip("/"))[-1]
    return name[:-4] if name.endswith(".git") else name


def _tracked(root: str) -> List[str]:
    result = _git(root, "ls-files", "-z")
    if result.returncode != 0:
        raise _fail(root, "git ls-files failed")
    items = (item.decode("utf-8", "surrogateescape") for item in result.stdout.split(b"\0") if item)
    return list(dict.fromkeys(items))


def _is_secret(path: str, home: str) -> bool:
    if not is_protected(path, home):
        return False
    if os.path.basename(path).lower() == ".npmrc":
        return not npmrc_is_safe(path)
    return True


def tracked_protected(root: str, home: str, settings: Settings) -> List[str]:
    globs = settings.not_secret.get(_repo_name(root), ())
    paths = ((rel, os.path.join(root, rel)) for rel in _tracked(root))
    return [path for rel, path in paths if _is_secret(path, home) and not _matches(rel, globs)]


def readable_files(roots: Sequence[str], home: str, settings: Settings) -> List[str]:
    seen = set()
    found = []
    for given in roots:
        root = git_root(given)
        if root is None:
            continue
        globs = settings.not_secret.get(_repo_name(root), ())
        try:
            candidates = _tracked(root)
        except GuardError:
            continue
        if ".npmrc" not in candidates and os.path.isfile(os.path.join(root, ".npmrc")):
            candidates.append(".npmrc")
        for rel in candidates:
            absolute = os.path.join(root, rel)
            if not is_protected(absolute, home) or not os.path.isfile(absolute):
                continue
            if _is_secret(absolute, home) and not _matches(rel, globs):
                continue
            real = os.path.realpath(absolute)
            if real != absolute and _is_secret(real, home):
                continue
            if real not in seen:
                seen.add(real)
                found.append(real)
    return found


def supported() -> bool:
    return sys.platform == "darwin" and os.path.exists(SANDBOX_EXEC)


def temp_roots(env: Mapping[str, str]) -> List[str]:
    candidates = ["/tmp", "/var/folders"]
    if env.get("TMPDIR"):
        candidates.append(env["TMPDIR"])
    return list(dict.fromkeys(os.path.realpath(path) for path in candidates))


def _sbpl_string(text: str) -> str:
    escaped = text.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
    return '"' + escaped + '"'


def _sbpl_regex(pattern: str) -> str:
    return "(regex " + _sbpl_string(pattern) + ")"


def _escape(text: str, ignore_case: bool) -> str:
    out = []
    for char in text:
        if ignore_case and char.lower() != char.upper():
            out.append("[" + char.lower() + char.upper() + "]")
        else:
            out.append(re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", char))
    return "".join(out)


def _glob(pattern: str, star: str, ignore_case: bool) -> str:
    return star.join(_escape(piece, ignore_case) for piece in pattern.split("*"))


def _alternatives(patterns: Sequence[str], star: str) -> str:
    return "(" + "|".join(_glob(pattern, star, True) for pattern in patterns) + ")"


def _to_regex(glob: str) -> str:
    return "^" + _glob(glob, ".*", False) + "$"


def build_profile(home: str, *, readable: Sequence[str] = (), opened: Sequence[str] = (), delete: bool = False,
                  temp: Sequence[str] = (), log_tag: Optional[str] = None) -> str:
    if not home:
        raise _fail("home", "must not be empty")
    home_prefix = "^" + _escape(os.path.realpath(home).rstrip("/"), True) + "/"
    names = "^.*/" + _alternatives(PROTECTED_NAMES, "[^/]*") + "$"
    home_paths = home_prefix + _alternatives(PROTECTED_HOME_PATHS, ".*") + "(/.*)?$"
    markers = "(" + "|".join(_escape(marker, True) for marker in PACKAGE_DIR_MARKERS) + ")"
    in_packages = "^.*" + markers + "(.*/)?" + _alternatives(PACKAGE_DIR_NAMES, "[^/]*") + "$"
    not_home = "(require-not " + _sbpl_regex(home_paths) + ")"
    readable_names = "^.*/" + _alternatives(READABLE_NAMES, "[^/]*") + "$"
    readable_home = [home_prefix + _glob(entry, ".*", True) + "$" for entry in READABLE_HOME_PATHS]
    package_names = "^.*" + markers + "(.*/)?" + _alternatives(PROTECTED_NAMES, "[^/]*") + "$"
    protected = "(regex " + _sbpl_string(names) + " " + _sbpl_string(home_paths) + ")"
    marking = ""
    if log_tag is not None:
        marking = "(with report) (with message " + _sbpl_string(log_tag) + ") "
    rules = ["(version 1)", "(allow default)"]
    verb = "allow" if log_tag is not None else "deny"
    rules.append("(" + verb + " " + GUARDED_OPS + " " + marking + protected + ")")
    exempt = ["(require-all (regex " + _sbpl_string(readable_names) + " " + _sbpl_string(in_packages) + ") "
              + not_home + ")",
              "(regex " + " ".join(_sbpl_string(pattern) for pattern in readable_home) + ")"]
    exempt += ["(subpath " + _sbpl_string(os.path.realpath(path)) + ")" for path in temp]
    exempt += ["(literal " + _sbpl_string(os.path.realpath(path)) + ")" for path in readable]
    rules.append("(allow " + GUARDED_OPS + " " + " ".join(exempt) + ")")
    if opened:
        rules.append("(allow " + GUARDED_OPS + " (regex "
                     + " ".join(_sbpl_string(_to_regex(glob)) for glob in opened) + "))")
    rules.append("(allow file-write-unlink file-link (require-all (regex " + _sbpl_string(package_names) + ") "
                 + not_home + "))")
    if delete:
        rules.append("(allow file-write-unlink " + protected + ")")
    programs = ["(literal " + _sbpl_string(program) + ")" for program in UNSANDBOXED_PROGRAMS]
    programs.append(_sbpl_regex("^.*/(" + "|".join(_escape(name, False) for name in UNSANDBOXED_NAMES) + ")$"))
    rules.append("(allow process-exec (with no-sandbox) " + " ".join(programs) + ")")
    return "".join(rules)


def wrap(cmd: Sequence[str], profile: str) -> List[str]:
    return [SANDBOX_EXEC, "-p", profile, *cmd]


def ensure_canary(tl_home: str) -> str:
    for relative, text in CANARY_FILES.items():
        path = os.path.join(tl_home, relative)
        if os.path.lexists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    return os.path.join(tl_home, "secret-guard/canary/.env")


def _cat(path: str, profile: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(wrap(["/bin/cat", path], profile), capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise _fail(path, "sandbox did not start: " + type(exc).__name__)


def self_check(home: str, tl_home: str) -> None:
    canary = ensure_canary(tl_home)
    control = os.path.join(os.path.dirname(canary), "control.txt")
    profile = build_profile(home, temp=())
    denied = _cat(canary, profile)
    if denied.returncode == 0 or CANARY_FILES["secret-guard/canary/.env"].strip().encode() in denied.stdout + denied.stderr:
        raise _fail(canary, "sandbox let a protected file be read")
    if _cat(control, profile).returncode != 0:
        raise _fail(control, "sandbox blocked an ordinary file")
