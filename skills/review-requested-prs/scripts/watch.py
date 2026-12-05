import json
import os
import pathlib
import tempfile
from typing import List, Optional, Set


def pr_key(pr: dict) -> str:
    return "%s#%d" % (pr["repository"]["nameWithOwner"], pr["number"])


def load_seen(path: pathlib.Path) -> Optional[Set[str]]:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    queue = data.get("queue")
    if not isinstance(queue, list) or not all(isinstance(key, str) for key in queue):
        return None
    return set(queue)


def save_seen(path: pathlib.Path, keys: Set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".")
    try:
        fh = os.fdopen(fd, "w")
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        _discard(name)
        raise
    try:
        with fh:
            json.dump({"queue": sorted(keys)}, fh)
        os.replace(name, str(path))
    except BaseException:
        _discard(name)
        raise


def _discard(name: str) -> None:
    try:
        os.unlink(name)
    except OSError:
        pass


def poll_once(state: pathlib.Path, rows: List[dict]) -> Optional[dict]:
    seen = load_seen(state)
    keys = {pr_key(row) for row in rows}
    new = []
    reported = set()
    for row in rows:
        key = pr_key(row)
        if (seen is not None and key in seen) or key in reported:
            continue
        reported.add(key)
        new.append(row)
    event = None
    if new:
        event = {"event": "new", "prs": [
            {"repo": row["repository"]["nameWithOwner"], "number": row["number"], "title": row["title"],
             "author": row["author"]["login"], "url": row["url"]}
            for row in new
        ]}
    save_seen(state, keys)
    return event
