"""Usage: pick.py <hub> <held.txt> [count]. Prints the wiki pages that expire first, earliest first."""
import fnmatch
import glob
import os
import re
import subprocess
import sys


def git(hub, *args):
    return subprocess.run(["git", "-C", hub, *args], check=True, capture_output=True, text=True).stdout.split("\n")


def main(hub, held_file, count=10):
    wiki = os.path.join(hub, "wiki")
    held = []
    if os.path.exists(held_file):
        with open(held_file, encoding="utf-8") as lines:
            held = [line.split()[0] for line in lines if line.strip()]
    pending = {}
    for branch in git(hub, "for-each-ref", "--format=%(refname:short)", "refs/heads/wiki-check-*"):
        if branch:
            for path in git(hub, "diff", "--name-only", "--relative=wiki", "origin/main...%s" % branch):
                pending[path] = branch
    due = []
    for path in glob.glob(os.path.join(glob.escape(wiki), "**", "*.md"), recursive=True):
        page = os.path.relpath(path, wiki)
        with open(path, encoding="utf-8") as text:
            match = re.search(r"^stale_after:\s*[\"']?(\d{4}-\d\d-\d\d)", text.read(), re.M)
        if match and not any(fnmatch.fnmatch(page, pattern) for pattern in held):
            due.append((match[1], page))
    for date, page in sorted(due):
        if page in pending:
            print("pending", pending[page], page)
        elif count:
            print("check", date, page)
            count -= 1
        else:
            break


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], *map(int, sys.argv[3:4]))
