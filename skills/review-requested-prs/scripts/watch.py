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
        with os.fdopen(fd, "w") as fh:
            json.dump({"queue": sorted(keys)}, fh)
        os.replace(name, str(path))
    except BaseException:
        os.unlink(name)
        raise


def poll_once(state: pathlib.Path, rows: List[dict]) -> Optional[dict]:
    seen = load_seen(state)
    keys = {pr_key(row) for row in rows}
    save_seen(state, keys)
    new = rows if seen is None else [row for row in rows if pr_key(row) not in seen]
    if not new:
        return None
    return {"event": "new", "prs": [
        {"repo": row["repository"]["nameWithOwner"], "number": row["number"], "title": row["title"],
         "author": row["author"]["login"], "url": row["url"]}
        for row in new
    ]}
