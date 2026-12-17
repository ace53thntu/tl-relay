import fnmatch, json, os, re, subprocess
from typing import List, NamedTuple, Optional, Sequence, Tuple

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
NPMRC_SECRET_KEY = re.compile(r"_(?:auth|authToken|password)[\"']?\s*=\s*(.*?)\s*$", re.IGNORECASE)
NPMRC_URL_PASSWORD = re.compile(r"://[^/\s:@]*:([^@/\s]*)@")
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
            lines = fh.read().splitlines()
    except OSError:
        return False
    for line in lines:
        match = NPMRC_SECRET_KEY.search(line)
        if match and not NPMRC_PLACEHOLDER.match(match.group(1)):
            return False
        for password in NPMRC_URL_PASSWORD.findall(line):
            if not NPMRC_PLACEHOLDER.match(password):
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
    url = result.stdout.decode("utf-8", "replace").strip()
    if result.returncode != 0 or not url:
        return ""
    url = url.splitlines()[0].strip()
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


def _link_target(root: str, relative: str) -> Optional[str]:
    absolute = os.path.join(root, relative)
    real = os.path.realpath(absolute)
    return real if real != os.path.join(os.path.realpath(root), relative) else None


def _secret(root: str, relative: str, home: str, globs: Sequence[str]) -> bool:
    target = _link_target(root, relative)
    if target is not None and _is_secret(target, home):
        return True
    if _matches(relative, globs):
        return False
    return _is_secret(os.path.join(root, relative), home)


def tracked_protected(root: str, home: str, settings: Settings) -> List[str]:
    globs = settings.not_secret.get(_repo_name(root), ())
    found = []
    for rel in _tracked(root):
        if _secret(root, rel, home, globs):
            target = _link_target(root, rel)
            found.append(target if target is not None and _is_secret(target, home) else os.path.join(root, rel))
    return list(dict.fromkeys(found))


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
            if _secret(root, rel, home, globs) or not os.path.isfile(absolute):
                continue
            real = os.path.realpath(absolute)
            if real not in seen:
                seen.add(real)
                found.append(real)
    return found
