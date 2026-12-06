import argparse
import datetime
import json
import math
import os
import pathlib
import subprocess
import sys
import tempfile
import time
from typing import List, Optional, Set


SEARCH_COMMAND = ["gh", "search", "prs", "--review-requested=@me", "--state=open",
                  "--limit", "100", "--json", "repository,number,title,author,url,createdAt"]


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


def clear_seen(path: pathlib.Path) -> None:
    try:
        os.unlink(str(path))
    except FileNotFoundError:
        pass


def recent(rows: List[dict], max_age_days: float, now: datetime.datetime) -> List[dict]:
    cutoff = now - datetime.timedelta(days=max_age_days)
    kept = []
    for row in rows:
        created = datetime.datetime.strptime(row["createdAt"], "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=datetime.timezone.utc)
        if created >= cutoff:
            kept.append(row)
    return kept


def poll_once(state: pathlib.Path, rows: List[dict], fresh: bool = False) -> Optional[dict]:
    seen = None if fresh else load_seen(state)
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


def search() -> List[dict]:
    result = subprocess.run(SEARCH_COMMAND, capture_output=True, text=True, encoding="utf-8", check=True, timeout=120)
    return json.loads(result.stdout)


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


def run(state: pathlib.Path, interval: float, rounds: Optional[int] = None, search_fn=search,
        sleep=time.sleep, out=sys.stdout, fresh: bool = False, max_age_days: float = 3.0,
        clock=_utcnow) -> None:
    if fresh:
        try:
            clear_seen(state)
        except OSError as exc:
            _emit({"event": "error", "message": str(exc)}, out)
    polled = 0
    while rounds is None or polled < rounds:
        if polled:
            sleep(interval)
        polled += 1
        try:
            rows = search_fn()
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError, ValueError) as exc:
            _emit({"event": "error", "message": _error_message(exc)}, out)
            continue
        try:
            rows = recent(rows, max_age_days, clock())
            event = poll_once(state, rows, fresh)
        except (KeyError, TypeError, ValueError) as exc:
            _emit({"event": "error", "message": "malformed search row: %r" % exc}, out)
            continue
        except OSError as exc:
            _emit({"event": "error", "message": str(exc)}, out)
            continue
        fresh = False
        if event is not None:
            _emit(event, out)


def _error_message(exc: BaseException) -> str:
    stderr = getattr(exc, "stderr", None)
    if isinstance(stderr, str) and stderr.strip():
        return stderr.strip()
    return str(exc)


def _emit(event: dict, out) -> None:
    print(json.dumps(event), file=out, flush=True)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True)
    parser.add_argument("--interval", type=float, default=300.0)
    parser.add_argument("--fresh", action="store_true")
    parser.add_argument("--max-age-days", type=float, default=3.0)
    args = parser.parse_args(argv)
    if not math.isfinite(args.interval) or args.interval <= 0:
        parser.error("--interval must be a positive finite number")
    if not math.isfinite(args.max_age_days) or args.max_age_days <= 0:
        parser.error("--max-age-days must be a positive finite number")
    run(pathlib.Path(args.state), args.interval, fresh=args.fresh, max_age_days=args.max_age_days)
    return 0


if __name__ == "__main__":
    sys.exit(main())
