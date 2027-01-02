import json
import os
import pathlib
import subprocess
import sys

SKILLS = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = SKILLS / "run-plan" / "scripts"
FAKE_GH = """import json, os, pathlib, sys
state = pathlib.Path(STATE)
data = json.loads(state.read_text())
if "GH_TOKEN" not in os.environ:
    sys.exit("gh needs its token")
if "GH_REPO" in os.environ or "GH_HOST" in os.environ:
    sys.exit("another repository is named in the environment")
if "--repo" not in sys.argv or sys.argv[sys.argv.index("--repo") + 1] != SLUG:
    sys.exit("gh was not pointed at origin")
if sys.argv[1:3] == ["pr", "view"]:
    if data.get("view_fails_after_merge") and "merge_args" in data:
        sys.exit("view refused")
    print(json.dumps(data["pr"]))
elif sys.argv[1:3] == ["pr", "merge"] and "--disable-auto" in sys.argv:
    data["disable_args"] = sys.argv[3:]
    state.write_text(json.dumps(data))
    if data.get("disable_fails"):
        sys.exit("disable refused")
elif sys.argv[1:3] == ["pr", "merge"]:
    data["merge_args"] = sys.argv[3:]
    if data.get("merge_fails"):
        state.write_text(json.dumps(data))
        sys.exit("merge refused")
    if not data.get("merge_queues"):
        data["pr"]["state"] = "MERGED"
        data["pr"].update(data.get("merged_as", {}))
    state.write_text(json.dumps(data))
    if data.get("merge_reply_lost"):
        sys.exit("reply lost")
else:
    sys.exit("unexpected gh call: %s" % sys.argv[1:])
"""


class MergeRepo:
    def __init__(self, temp):
        self.temp = pathlib.Path(temp).resolve()
        self.origin = self.temp / "shop.git"
        self.slug = f"{self.temp.name}/shop"
        self.path = self.temp / "work" / "shop"
        self.state = self.temp / "gh.json"
        self.config = self.temp / "config.yaml"
        self.record = self.temp / "record.json"
        bin_dir = self.temp / "bin"
        bin_dir.mkdir()
        (bin_dir / "fake_gh.py").write_text(f"STATE, SLUG = {str(self.state)!r}, {self.slug!r}\n{FAKE_GH}")
        (bin_dir / "gh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "{bin_dir}/fake_gh.py" "$@"\n')
        (bin_dir / "gh").chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GH_TOKEN="fake",
                        PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True, env=self.env)
        self.path.parent.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.path)], check=True, env=self.env)
        self.git("remote", "add", "origin", str(self.origin))
        self.base = self.commit({"notes/a.md": "one\n", "src/app.py": "print(1)\n", "lint.txt": "old failure\n"})
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "-c", "topic")
        self.write_config()

    def git(self, *args):
        done = subprocess.run(["git", "-C", str(self.path), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True, env=self.env)
        return done.stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def advance_main(self, files):
        self.git("switch", "-q", "main")
        sha = self.commit(files)
        self.git("push", "-q", "origin", "main")
        self.git("switch", "-q", "topic")
        return sha

    def write_config(self, approve="goal", repo="shop", **changes):
        entry = {"checks": [["true"]], "protected": ["guard/**"], "evaluated": ["skills/**/*.md"]}
        entry.update(changes)
        self.config.write_text(json.dumps({"autonomy": {"approve": approve, "merge": {repo: entry}}}))

    def open_pr(self, kind="final-review", base=None, **changes):
        head = self.git("rev-parse", "HEAD")
        self.record.write_text(json.dumps({"kind": kind, "base": base or self.base, "head": head}))
        pr = {"state": "OPEN", "isDraft": False, "baseRefName": "main", "headRefOid": head, "statusCheckRollup": [],
              "reviewDecision": "", "reviews": []}
        pr.update(changes)
        self.state.write_text(json.dumps({"pr": pr}))
        return head

    def gate(self, command="check", cwd=None):
        done = subprocess.run([sys.executable, str(SCRIPTS / "merge_gate.py"), command, "--config", str(self.config),
                               "--worktree", str(self.path), "--pr", "7", "--record", str(self.record)],
                              capture_output=True, text=True, env=self.env, cwd=cwd)
        try:
            return done.returncode, json.loads(done.stdout)
        except ValueError:
            return done.returncode, {"reasons": [done.stdout + done.stderr]}

    def merge_args(self):
        return json.loads(self.state.read_text()).get("merge_args")

    def disable_args(self):
        return json.loads(self.state.read_text()).get("disable_args")
