import json
import os
import pathlib
import subprocess
import sys

SKILLS = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = SKILLS / "run-plan" / "scripts"
FAKE_VITEST = """import json, pathlib, sys, time
report, files = sys.argv[1], sys.argv[2:]
results = []
for name in files:
    path = pathlib.Path(name)
    entry = {"name": str(path.resolve()), "status": "passed", "message": "", "assertionResults": []}
    for row in path.read_text().splitlines():
        title, source, expected = [part.strip() for part in row.split("|")]
        if not pathlib.Path(source).is_file():
            entry.update(status="failed", message="Cannot find module '%s'" % source, assertionResults=[])
            break
        value = pathlib.Path(source).read_text().strip()
        if value == "silent":
            sys.exit("no report today")
        if value == "hang":
            time.sleep(60)
        case = {"fullName": title, "status": "passed", "failureMessages": []}
        if expected == "skip":
            case["status"] = "skipped"
        elif value == "throw":
            case.update(status="failed", failureMessages=["TypeError: total is not a function"])
        elif value != expected:
            case.update(status="failed", failureMessages=["AssertionError: expected %s to be %s" % (value, expected)])
        if case["status"] == "failed":
            entry["status"] = "failed"
        entry["assertionResults"].append(case)
    results.append(entry)
pathlib.Path(report).write_text(json.dumps({"testResults": results}))
"""


class RedRepo:
    def __init__(self, temp):
        self.temp = pathlib.Path(temp)
        self.path = self.temp / "repo"
        self.path.mkdir()
        self.runner = self.temp / "fake_vitest.py"
        self.runner.write_text(FAKE_VITEST)
        self.profile = self.temp / "red-check.json"
        self.write_profile()
        self.git("init", "-q")
        self.commit({"README.md": "shop"})

    def write_profile(self, **changes):
        data = {"runner": "vitest", "command": [sys.executable, str(self.runner), "{report}", "{files}"],
                "source": ["src/**/*.ts", "!**/*.d.ts"], "tests": ["**/*.test.ts", "test/**"],
                "run": ["src/**/*.test.ts"], "skip": ["**/*.integration.*"]}
        data.update(changes)
        self.profile.write_text(json.dumps(data))

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        done = subprocess.run(["git", "-C", str(self.path), "-c", "user.name=Test", "-c", "user.email=test@example.com",
                               "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, text=True, env=env)
        return done.stdout.strip()

    def commit(self, files):
        for name, text in files.items():
            path = self.path / name
            if text is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "change")
        return self.git("rev-parse", "HEAD")

    def check(self, command, *args):
        done = subprocess.run([sys.executable, str(SCRIPTS / "red_check.py"), command, "--worktree", str(self.path),
                               "--profile", str(self.profile), *args], capture_output=True, text=True)
        try:
            return done.returncode, json.loads(done.stdout)
        except ValueError:
            return done.returncode, {"stdout": done.stdout, "stderr": done.stderr}
