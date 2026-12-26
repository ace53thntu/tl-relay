import fnmatch, functools, os, re, stat, subprocess, sys
from typing import List, Mapping, NamedTuple, Optional, Sequence, Set, Tuple

REPO_GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")
SETTINGS_FILE = "secret-guard.json"
PROTECTED_NAMES = (".env", ".env.*", ".env.keys", "*.key", "*.pem", "*.p8", "*.p12", "*.jks", "*.keystore", ".npmrc")
COMMITTED_NAMES = (".env", ".env.*")
READABLE_NAMES = (".env.*.example", ".env.*.sample", ".env.*.template", ".env.example", ".env.sample",
                  ".env.template", "cert.pem", "cacert.pem", "*bundle.pem", "debug*.keystore")
PROTECTED_HOME_PATHS = (".ssh", ".aws", ".netrc", ".docker/config.json", ".config/gh/hosts.yml")
READABLE_HOME_PATHS = (".ssh/config", ".ssh/known_hosts", ".ssh/*.pub", ".codegraph/daemon.key")
PACKAGE_DIR_MARKERS = ("/node_modules/", "/.pnpm-store/", "/pnpm/store/", "/.yarn/", "/.npm/")
PACKAGE_DIR_NAMES = ("*.pem", "*.key")
SESSION_KEY = "^.*/sessions/[0-9]+[.]" + "[0-9a-f]" * 64 + "[.]key$"
NPMRC_SECRET_KEY = re.compile(r"(?<![A-Za-z0-9])_(?:auth|authToken|password)[\"']?\s*=\s*(.*?)\s*$", re.IGNORECASE)
NPMRC_URL_USER = re.compile(r"//([^/\s]*)@")
DOCKER_SECRET_KEYS = ("auth", "password", "identitytoken", "registrytoken", "httpheaders")
DOCKER_PROXY_KEYS = ("httpproxy", "httpsproxy", "ftpproxy", "allproxy")
PRIVATE_KEY_MARK = "-----BEGIN"
SANDBOX_EXEC = "/usr/bin/sandbox-exec"
SBPL_CHUNK = 200
DENIAL_TEXT = b"Operation not permitted"
DATA_VOLUME = "/system/volumes/data"
ALIAS_ROOTS = ("/.vol/", "/.nofollow/", "/.resolve/")
GUARDED_OPS = "file-read-data file-write-unlink file-link"
UNSANDBOXED_PROGRAMS = ("/bin/ps", "/usr/bin/top", "/usr/bin/log", "/usr/bin/sandbox-exec")
UNSANDBOXED_NAMES = ("Google Chrome", "Google Chrome for Testing", "Chromium", "chrome-headless-shell")
CANARY_FILES = {"secret-guard/canary/.env": "TL_RELAY_CANARY\n", "secret-guard/canary/control.txt": "control\n"}
PLAIN_HEAD = re.compile(r"ref: refs/.+\n?|[0-9a-f]{40}\n?")
PLAIN_GIT_FILE = re.compile(r"gitdir: ([^\r\n]+)\n?")
PLAIN_CONFIG_LINE = re.compile(r"""\s*(?:[#;].*|\[[a-z0-9.-]+(?: "[^"\\]*")?\]|[a-z][a-z0-9-]*\s*=[^"\\]*)?""")
LAYOUT_CONFIG_WORDS = ("bare", "worktree", "repositoryformatversion", "extensions")
LAYOUT_CONFIG_LINES = ("bare = false", "repositoryformatversion = 0")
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
    import json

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


def without_data_volume(path: str) -> str:
    parts = path.split("/", 4)
    if "/".join(parts[:4]).casefold() != DATA_VOLUME:
        return path
    return "/" + "".join(parts[4:])


def folded(path: str) -> str:
    if path.isascii():
        return path.lower()
    import unicodedata

    return unicodedata.normalize("NFD", path).casefold()


def real_path(path: str) -> str:
    real = os.path.realpath(path)
    plain = without_data_volume(real)
    if plain in (real, "/"):
        return plain
    known = real
    while not os.path.exists(known):
        known = os.path.dirname(known)
    other = without_data_volume(known)
    same = os.path.realpath(plain) == plain and os.path.exists(other) and os.path.samefile(known, other)
    return plain if same else real


def spellings(path: str) -> Tuple[str, str]:
    directory, name = os.path.split(os.path.normpath(path))
    return real_path(path), os.path.join(real_path(directory), name)


@functools.lru_cache(maxsize=None)
def _compiled(patterns: Tuple[str, ...]):
    return re.compile("|".join("(?:" + fnmatch.translate(pattern) + ")" for pattern in patterns))


def _matches(name: str, patterns: Sequence[str]) -> bool:
    return bool(patterns) and _compiled(tuple(patterns)).match(name) is not None


@functools.lru_cache(maxsize=None)
def _home_prefix(home: str) -> str:
    return folded(without_data_volume(home)).rstrip("/") + "/"


def is_protected(path: str, home: str) -> bool:
    lowered = folded(without_data_volume(path))
    home_prefix = _home_prefix(home)
    if lowered.startswith(home_prefix):
        relative = lowered[len(home_prefix):].rstrip("/")
        if _matches(relative, READABLE_HOME_PATHS):
            return False
        for entry in PROTECTED_HOME_PATHS:
            if relative == entry or relative.startswith(entry + "/"):
                return True
    if re.fullmatch(SESSION_KEY, lowered, re.DOTALL):
        return False
    name = lowered.rsplit("/", 1)[-1]
    if not _matches(name, PROTECTED_NAMES) or _matches(name, READABLE_NAMES):
        return False
    return not (any(marker in lowered for marker in PACKAGE_DIR_MARKERS) and _matches(name, PACKAGE_DIR_NAMES))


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


def docker_config_is_safe(path: str) -> bool:
    import json

    def checked(pairs):
        for key, value in pairs:
            name = key.casefold()
            if name in DOCKER_SECRET_KEYS and value:
                raise ValueError("credential")
            if name == "auths" and value and (not isinstance(value, dict) or any(value.values()) or any("@" in k for k in value)):
                raise ValueError("credential")
            if name in DOCKER_PROXY_KEYS and "@" in str(value):
                raise ValueError("credential")
        text = json.dumps(pairs, ensure_ascii=False)
        if PRIVATE_KEY_MARK in text or NPMRC_URL_USER.search(text):
            raise ValueError("credential")
        return dict(pairs)

    try:
        with open(path, encoding="utf-8") as fh:
            return isinstance(json.load(fh, object_pairs_hook=checked), dict)
    except (OSError, ValueError, RecursionError):
        return False


def _git(root: str, *args: str, stdin: Optional[bytes] = None) -> subprocess.CompletedProcess:
    env = {key: value for key, value in os.environ.items() if key not in REPO_GIT_VARS}
    env["GIT_NO_LAZY_FETCH"] = "1"
    # protocol.allow yields to a repository's protocol.<name>.allow; an empty GIT_ALLOW_PROTOCOL does not.
    env["GIT_ALLOW_PROTOCOL"] = ""
    return subprocess.run(["git", "-C", root, "-c", "core.fsmonitor=false", "-c", "protocol.allow=never", *args],
                          capture_output=True, env=env, input=stdin)


def _git_toplevel(directory: str) -> Optional[str]:
    result = _git(directory, "rev-parse", "--show-toplevel")
    top = result.stdout.decode("utf-8", "replace").strip()
    if result.returncode != 0 or not top:
        return None
    return real_path(top)


def _looks_bare(directory: str) -> bool:
    return all(os.path.exists(os.path.join(directory, name)) for name in ("HEAD", "objects", "refs"))


def _plain_text(path: str) -> str:
    if os.path.islink(path):
        return ""
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _plain_config(text: str) -> bool:
    if not text.startswith("["):
        return False
    for line in text.lower().splitlines():
        if not PLAIN_CONFIG_LINE.fullmatch(line):
            return False
        if any(word in line for word in LAYOUT_CONFIG_WORDS) and line.strip() not in LAYOUT_CONFIG_LINES:
            return False
    return True


def _plain_git_entry(directory: str) -> bool:
    entry = os.path.join(directory, ".git")
    if os.path.islink(entry):
        return False
    git_dir = common = entry
    if os.path.isdir(entry):
        if os.path.lexists(os.path.join(entry, "commondir")):
            return False
    else:
        target = PLAIN_GIT_FILE.fullmatch(_plain_text(entry))
        if not target:
            return False
        git_dir = common = os.path.join(directory, target.group(1))
        if os.path.lexists(os.path.join(git_dir, "commondir")):
            common = os.path.join(git_dir, _plain_text(os.path.join(git_dir, "commondir")).rstrip("\n"))
    return (PLAIN_HEAD.fullmatch(_plain_text(os.path.join(git_dir, "HEAD"))) is not None
            and all(os.path.isdir(os.path.join(common, name)) for name in ("objects", "refs"))
            and _plain_config(_plain_text(os.path.join(common, "config"))))


def git_root(path: str) -> Optional[str]:
    directory = path if os.path.isdir(path) else os.path.dirname(path)
    if not os.path.isdir(directory):
        return None
    current = real_path(directory)
    while True:
        if _looks_bare(current):
            break
        if os.path.lexists(os.path.join(current, ".git")):
            if _plain_git_entry(current):
                return current
            break
        parent = os.path.dirname(current)
        if parent == current:
            return None
        current = parent
    return _git_toplevel(directory)


def _repo_name(root: str) -> str:
    result = _git(root, "config", "--get-all", "remote.origin.url")
    values = [line.strip() for line in result.stdout.decode("utf-8", "replace").splitlines()]
    last_reset = max((i for i, value in enumerate(values) if not value), default=-1)
    url = next(iter(values[last_reset + 1:]), "")
    if result.returncode != 0 or not url:
        return ""
    name = re.split(r"[/:]", url.rstrip("/"))[-1]
    return name[:-4] if name.endswith(".git") else name


def _not_secret_globs(root: str, settings: Settings) -> Tuple[str, ...]:
    return settings.not_secret.get(_repo_name(root), ()) if settings.not_secret else ()


def _tracked(root: str) -> List[str]:
    result = _git(root, "ls-files", "-z")
    if result.returncode != 0:
        raise _fail(root, "git ls-files failed")
    items = (item.decode("utf-8", "surrogateescape") for item in result.stdout.split(b"\0") if item)
    return list(dict.fromkeys(items))


def _is_secret(path: str, home: str) -> bool:
    if not is_protected(path, home):
        return False
    if os.path.basename(path).casefold() == ".npmrc":
        return not npmrc_is_safe(path)
    return True


def tracked_protected(root: str, home: str, settings: Settings) -> List[str]:
    globs = _not_secret_globs(root, settings)
    paths = ((rel, os.path.join(root, rel)) for rel in _tracked(root))
    return [path for rel, path in paths if _is_secret(path, home) and not _matches(rel, globs)]


def _held_blobs(root: str, wanted: Set[bytes]) -> Optional[dict]:
    held: dict = {}
    staged = _git(root, "ls-files", "-s", "-z")
    if staged.returncode != 0:
        return None
    for item in staged.stdout.split(b"\0"):
        head, _, name = item.partition(b"\t")
        fields = head.split()
        if name in wanted and len(fields) == 3:
            held.setdefault(name, set()).add(fields[1])
    committed = _git(root, "ls-tree", "-r", "-z", "HEAD")
    if committed.returncode == 0:
        for item in committed.stdout.split(b"\0"):
            head, _, name = item.partition(b"\t")
            fields = head.split()
            if name in wanted and len(fields) == 3:
                held.setdefault(name, set()).add(fields[2])
    return held


def content_known(root: str, paths: Sequence[str]) -> List[str]:
    regular = []
    for path in paths:
        try:
            if "\n" not in path and "\r" not in path and stat.S_ISREG(os.lstat(path).st_mode):
                regular.append(path)
        except OSError:
            pass
    if not regular:
        return []
    held = _held_blobs(root, {os.fsencode(os.path.relpath(path, root)) for path in regular})
    if held is None:
        return []
    hashed = _git(root, "hash-object", "--no-filters", "--stdin-paths",
                  stdin=b"".join(os.fsencode(path) + b"\n" for path in regular))
    hashes = hashed.stdout.split()
    if hashed.returncode != 0 or len(hashes) != len(regular):
        return []
    known = {path: digest for path, digest in zip(regular, hashes)}
    return [path for path in paths
            if path in known and known[path] in held.get(os.fsencode(os.path.relpath(path, root)), ())]


def committed_env(root: str, tracked: Sequence[str], home: str) -> Set[str]:
    other_names = tuple(name for name in PROTECTED_NAMES if name not in COMMITTED_NAMES)
    homes = (home, real_path(home))
    paths = []
    for rel in tracked:
        name = os.path.basename(rel).casefold()
        if not _matches(name, COMMITTED_NAMES) or _matches(name, other_names):
            continue
        inside = os.path.join(root, os.path.dirname(rel), "x")
        if not any(is_protected(inside, base) for base in homes):
            paths.append(rel)
    if not paths:
        return set()
    listed = _git(root, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    if listed.returncode != 0:
        return set()
    in_head = {os.fsdecode(item) for item in listed.stdout.split(b"\0") if item} & set(paths)
    if not in_head:
        return set()
    checked = _git(root, "check-ignore", "--no-index", "-z", "--stdin",
                   stdin=b"".join(os.fsencode(rel) + b"\0" for rel in sorted(in_head)))
    if checked.returncode not in (0, 1) or checked.stderr:
        return set()
    ignored = {os.fsdecode(item) for item in checked.stdout.split(b"\0") if item}
    return in_head - ignored


def blocking_files(root: str, home: str, settings: Settings) -> List[str]:
    protected = tracked_protected(root, home, settings)
    if not protected:
        return []
    committed = committed_env(root, _tracked(root), home)
    return [path for path in protected if os.path.relpath(path, root) not in committed]


def readable_files(roots: Sequence[str], home: str, settings: Settings) -> List[str]:
    seen = set()
    found = []
    targets = None
    for given in roots:
        root = git_root(given)
        if root is None:
            continue
        committed = None
        globs = _not_secret_globs(root, settings)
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
                if committed is None:
                    committed = committed_env(root, candidates, home)
                if rel not in committed:
                    continue
            real = real_path(absolute)
            if real != absolute and (_is_secret(real, home) or _is_secret(real, real_path(home))
                                     or is_protected(os.path.join(os.path.dirname(real), "x"), real_path(home))):
                continue
            if targets is None:
                targets = protected_link_targets(home)
            if any(_is_inside(real, target) for target in targets):
                continue
            if real not in seen:
                seen.add(real)
                found.append(real)
    return found


def safe_home_npmrc(home: str) -> List[str]:
    path = os.path.join(home, ".npmrc")
    real = real_path(path)
    canonical = real_path(home)
    if not os.path.isfile(real) or not npmrc_is_safe(real):
        return []
    if real != os.path.join(canonical, ".npmrc"):
        if _is_secret(real, canonical) or is_protected(os.path.join(os.path.dirname(real), "x"), canonical):
            return []
        if any(_is_inside(real, target) for target in protected_link_targets(home)):
            return []
    return [real]


def safe_home_docker_config(home: str) -> List[str]:
    path = os.path.join(real_path(home), ".docker", "config.json")
    if real_path(path) != path or not os.path.isfile(path) or not docker_config_is_safe(path):
        return []
    return [path]


def supported() -> bool:
    return sys.platform == "darwin" and os.path.exists(SANDBOX_EXEC)


def temp_roots(env: Mapping[str, str]) -> List[str]:
    roots = [real_path("/tmp"), real_path("/var/folders")]
    if env.get("TMPDIR"):
        path = "/" + os.path.abspath(env["TMPDIR"]).lstrip("/")
        for link in ("/tmp", "/var"):
            if path.startswith(link + "/"):
                path = real_path(link) + path[len(link):]
        real = real_path(env["TMPDIR"])
        if real in (path, without_data_volume(path)):
            roots.append(real)
    return list(dict.fromkeys(roots))


def _sbpl_string(text: str) -> str:
    chunks = []
    for start in range(0, max(len(text), 1), SBPL_CHUNK):
        escaped = text[start:start + SBPL_CHUNK].replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        chunks.append('"' + escaped + '"')
    return chunks[0] if len(chunks) == 1 else "(string-append " + " ".join(chunks) + ")"


def _sbpl_regex(pattern: str) -> str:
    return "(regex " + _sbpl_string(pattern) + ")"


def _escape(text: str, ignore_case: bool) -> str:
    out = []
    for char in text:
        if ignore_case and char.lower() != char.upper():
            if char.isascii():
                out.append("[" + char.lower() + char.upper() + "]")
            else:
                out.append("(" + char.lower() + "|" + char.upper() + ")")
        else:
            out.append(re.sub(r"([.^$*+?()\[\]{}|\\])", r"\\\1", char))
    return "".join(out)


def _glob(pattern: str, star: str, ignore_case: bool) -> str:
    return star.join(_escape(piece, ignore_case) for piece in pattern.split("*"))


def _alternatives(patterns: Sequence[str], star: str) -> str:
    return "(" + "|".join(_glob(pattern, star, True) for pattern in patterns) + ")"


def _filter(kind: str, path: str) -> str:
    return "(" + kind + " " + _sbpl_string(path) + ")"


def _is_inside(path: str, directory: str) -> bool:
    return (folded(path) + "/").startswith(folded(directory).rstrip("/") + "/")


def _links_below(entry: str, root: str, real_home: str) -> List[Tuple[str, str]]:
    links = []
    visited = set()
    pending = [(entry, root)]
    for relative, path in pending:
        directory = real_path(path)
        if directory in visited or _is_inside(real_home, directory):
            continue
        visited.add(directory)
        try:
            with os.scandir(directory) as items:
                for item in items:
                    below = (relative + "/" + item.name, item.path)
                    if item.is_symlink():
                        links.append(below)
                    if os.path.isdir(item.path):
                        pending.append(below)
        except OSError:
            continue
    return links


def _home_links(real_home: str) -> List[Tuple[str, str, str]]:
    paths = []
    for entry in PROTECTED_HOME_PATHS:
        plain = real_home + "/" + entry
        paths.append((entry, os.path.join(real_path(os.path.dirname(plain)), os.path.basename(plain))))
        paths += _links_below(entry, plain, real_home)
    links = []
    for relative, path in paths:
        target = real_path(path)
        if target == real_home + "/" + relative or _is_inside(real_home, target):
            continue
        if os.path.isfile(target) or os.path.isdir(target) or not os.path.exists(target):
            links.append((relative, path, target))
    return links


def protected_link_targets(home: str) -> List[str]:
    real_home = real_path(home).rstrip("/")
    return sorted({target for relative, _, target in _home_links(real_home)
                   if not _matches(relative.casefold(), READABLE_HOME_PATHS)})


def _below_link(glob: str, link: str) -> List[str]:
    rests = []
    for cut, char in enumerate(glob, 1):
        head = glob[:cut]
        if char == "/" and head == link + "/":
            rests.append(glob[cut:])
        elif char in "/*" and "*" in head and re.fullmatch(_glob(head, ".*", False), link + "/"):
            rests.append(("*" if char == "*" else "") + glob[cut:])
    return list(dict.fromkeys(rests))


def _below_target(target: str, rest: str, ignore_case: bool) -> str:
    return _sbpl_regex("^" + _escape(target, True) + "/" + _glob(rest, ".*", ignore_case) + "$")


def _named_npmrc(path: str) -> bool:
    return os.path.basename(os.path.normpath(path)).casefold() == ".npmrc"


def _opened_filters(glob: str, real_home: str, links: Sequence[Tuple[str, str, str]]) -> List[str]:
    npmrc = _named_npmrc(glob)
    if "*" not in glob:
        target = real_path(glob)
        return [] if npmrc and not _named_npmrc(target) else [_filter("literal", target)]
    head, _, tail = glob.partition("*")
    directory, base = os.path.split(head)
    if directory:
        glob = os.path.join(real_path(directory), base) + "*" + tail
    pattern = "^" + _glob(glob, ".*", False) + "$"
    filters = [_sbpl_regex(pattern)]
    for relative, path, target in links:
        for spelling in dict.fromkeys((real_home + "/" + relative, path)):
            if re.match(pattern, spelling) and (_named_npmrc(target) or not npmrc):
                filters.append(_filter("literal", target))
            if not os.path.isfile(target):
                filters += [_below_target(target, rest, False) for rest in _below_link(glob, spelling)]
    return list(dict.fromkeys(filters))


def _same_folder(path: str, other: str) -> bool:
    try:
        return os.path.samefile(real_path(path), other or "/")
    except OSError:
        return False


def _home_entry(glob: str, real_home: str) -> Optional[str]:
    parts = glob.split("/")
    for count in range(len(parts) - 1, 0, -1):
        rest = os.path.normpath("/".join(parts[count:]).lstrip("/")).casefold() + "/"
        entry = next((entry for entry in PROTECTED_HOME_PATHS if rest.startswith(entry + "/")), None)
        if entry is not None and _same_folder("/".join(parts[:count]) + "/", real_home):
            return entry
    return None


def _home_parents() -> List[str]:
    parents = set()
    for entry in PROTECTED_HOME_PATHS:
        parts = entry.split("/")
        parents.update("/".join(parts[:count]) for count in range(1, len(parts)))
    return sorted(parents)


def _target_parents(real_home: str, targets: Sequence[str]) -> List[str]:
    parents = set()
    for target in targets:
        parent = os.path.dirname(target)
        while _is_inside(parent, real_home) and not _is_inside(real_home, parent):
            parents.add(parent)
            parent = os.path.dirname(parent)
    return sorted(parents)


def build_profile(home: str, *, readable: Sequence[str] = (), opened: Sequence[str] = (), delete: bool = False,
                  temp: Sequence[str] = (), log_tag: Optional[str] = None,
                  settings_path: Optional[str] = None) -> str:
    if not home:
        raise _fail("home", "must not be empty")
    real_home = real_path(home).rstrip("/")
    names = "^.*/" + _alternatives(PROTECTED_NAMES, "[^/]*") + "$"
    below_home = "^" + _escape(real_home, True) + "/"
    links = _home_links(real_home)
    targets = sorted({target for relative, _, target in links if not _matches(relative.lower(), READABLE_HOME_PATHS)})
    home_paths = " ".join([_sbpl_regex(below_home + _alternatives(PROTECTED_HOME_PATHS, ".*") + "(/.*)?$")]
                          + [_filter("subpath", target) for target in targets])
    home_parents = " ".join([_sbpl_regex(below_home + _alternatives(_home_parents(), "") + "$")]
                            + [_filter("literal", parent) for parent in _target_parents(real_home, targets)])
    markers = "(" + "|".join(_escape(marker, True) for marker in PACKAGE_DIR_MARKERS) + ")"
    in_packages = "^.*" + markers + "(.*/)?" + _alternatives(PACKAGE_DIR_NAMES, "[^/]*") + "$"
    package_names = "^.*" + markers + "(.*/)?" + _alternatives(PROTECTED_NAMES, "[^/]*") + "$"
    readable_names = "^.*/" + _alternatives(READABLE_NAMES, "[^/]*") + "$"
    protected_names = "(require-all (regex " + _sbpl_string(names) + ") (require-not (vnode-type DIRECTORY)))"
    marking = ""
    if log_tag is not None:
        marking = "(with report) (with message " + _sbpl_string(log_tag) + ") "
    verb = "allow" if log_tag is not None else "deny"
    rules = ["(version 1)", "(allow default)"]
    rules.append("(" + verb + " " + GUARDED_OPS + " " + marking + protected_names + ")")
    rules.append("(allow " + GUARDED_OPS + " (regex " + _sbpl_string(readable_names) + " "
                 + _sbpl_string(in_packages) + " " + _sbpl_string(SESSION_KEY) + "))")
    rules.append("(allow file-write-unlink file-link (regex " + _sbpl_string(package_names) + "))")
    rules.append("(" + verb + " " + GUARDED_OPS + " " + marking + home_paths + ")")
    home_directories = "(require-all (vnode-type DIRECTORY) (require-any " + home_paths + "))"
    rules.append("(allow file-read-data " + home_directories + ")")
    rules.append("(" + verb + " file-clone " + marking + home_directories + ")")
    rules.append("(" + verb + " file-write-unlink " + marking + home_parents + ")")
    exempt = [_sbpl_regex(below_home + _alternatives(READABLE_HOME_PATHS, ".*") + "$")]
    exempt += [_below_target(target, rest, True) for relative, _, target in links if not os.path.isfile(target)
               for glob in READABLE_HOME_PATHS for rest in _below_link(glob, relative.lower())]
    exempt += [_filter("subpath", path) for path in temp]
    exempt += [_filter("literal", path) for path in readable]
    by_entry = {}
    for glob in opened:
        by_entry.setdefault(_home_entry(glob, real_home), []).extend(_opened_filters(glob, real_home, links))
    exempt += by_entry.pop(None, [])
    for entry, filters in by_entry.items():
        if filters:
            others = [other for other in PROTECTED_HOME_PATHS if other != entry]
            closed = [_sbpl_regex(below_home + _alternatives(others, ".*") + "(/.*)?$")]
            closed += [_filter("subpath", target) for target in sorted({target for relative, _, target in links
                       if not (relative + "/").startswith(entry + "/")})]
            closed.append("(require-all " + _sbpl_regex(names) + " (require-not (regex " + _sbpl_string(readable_names)
                          + " " + _sbpl_string(in_packages) + " " + _sbpl_string(SESSION_KEY) + ")))")
            own = _sbpl_regex(below_home + _alternatives([entry], ".*") + "(/.*)?$")
            exempt.append("(require-all (require-any " + " ".join(filters) + ") (require-any " + own
                          + " (require-not (require-any " + " ".join(closed) + "))))")
    rules.append("(allow " + GUARDED_OPS + " " + " ".join(exempt) + ")")
    if delete:
        rules.append("(allow file-write-unlink " + protected_names + " " + home_paths + ")")
    programs = [_filter("literal", program) for program in UNSANDBOXED_PROGRAMS]
    programs.append(_sbpl_regex("^.*/(" + "|".join(_escape(name, False) for name in UNSANDBOXED_NAMES) + ")$"))
    rules.append("(allow process-exec (with no-sandbox) " + " ".join(programs) + ")")
    if settings_path is not None:
        literals = " ".join(_filter("literal", path) for path in dict.fromkeys(spellings(settings_path)))
        rules.append("(" + verb + " file-write* file-write-unlink file-link " + marking + literals + ")")
    return "".join(rules)


def wrap(cmd: Sequence[str], profile: str) -> List[str]:
    return [SANDBOX_EXEC, "-p", profile, *cmd]


def ensure_canary(tl_home: str) -> str:
    for relative, text in CANARY_FILES.items():
        path = os.path.join(tl_home, relative)
        if os.path.lexists(path):
            continue
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        except FileExistsError:
            continue
        except OSError as exc:
            raise _fail(path, "cannot write canary: " + type(exc).__name__)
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
    secret = CANARY_FILES["secret-guard/canary/.env"].strip().encode()
    if denied.returncode == 0 or secret in denied.stdout + denied.stderr:
        raise _fail(canary, "sandbox let a protected file be read")
    if DENIAL_TEXT not in denied.stderr:
        raise _fail(canary, "read failed without a sandbox denial")
    allowed = _cat(control, profile)
    if allowed.returncode != 0:
        blocked = DENIAL_TEXT in allowed.stderr
        raise _fail(control, "sandbox blocked an ordinary file" if blocked else "read failed without a sandbox denial")
