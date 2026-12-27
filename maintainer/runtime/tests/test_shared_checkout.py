import unittest

import fixture
from runtime import shared_checkout


def loss(text, paths=()):
    return shared_checkout.loses_work(tuple(text.split()), lambda word: word in paths)


class LosesWork(unittest.TestCase):
    def check(self, blocked, allowed, paths=("a.md",)):
        for text, name in blocked.items():
            with self.subTest(blocked=text):
                self.assertEqual(loss(text, paths), name)
        for text in allowed:
            with self.subTest(allowed=text):
                self.assertIsNone(loss(text, paths))

    def test_stash(self):
        self.check({"stash": "git stash push", "stash -u": "git stash push", "stash push -- a.md": "git stash push",
                    "stash pop": "git stash pop", "stash apply": "git stash apply", "stash drop": "git stash drop",
                    "stash clear": "git stash clear"},
                   ["stash list", "stash show -p stash@{0}"])

    def test_commit(self):
        self.check({"commit -m x": "git commit", "commit --amend": "git commit"}, ["log", "status"])

    def test_reset(self):
        self.check({"reset --hard": "git reset --hard", "reset -q --hard origin/main": "git reset --hard",
                    "reset --merge": "git reset --merge"},
                   ["reset", "reset -q -- a.md", "reset --soft HEAD~1", "reset -- --hard"])

    def test_clean(self):
        self.check({"clean -fd": "git clean", "clean -f -- a.md": "git clean", "clean -fd -enotes": "git clean"}, ["clean -n", "clean -nd", "clean -d --dry-run"])

    def test_restore(self):
        self.check({"restore a.md": "git restore", "restore .": "git restore", "restore -SW a.md": "git restore",
                    "restore --staged --worktree a.md": "git restore"},
                   ["restore --staged a.md", "restore -S a.md"])

    def test_switch(self):
        name = "git switch --discard-changes"
        self.check({"switch -f main": name, "switch --force main": name, "switch --discard-changes main": name,
                    "switch -qf main": name},
                   ["switch main", "switch -c new origin/main", "switch -cfix origin/main"])

    def test_checkout(self):
        name = "git checkout of files"
        self.check({"checkout -- a.md": name, "checkout HEAD -- a.md": name, "checkout HEAD a.md": name,
                    "checkout a.md": name, "checkout -f main": name, "checkout -qf main": name, "checkout -p": name},
                   ["checkout main", "checkout -", "checkout main --", "checkout -b new origin/main",
                    "checkout -qb new origin/main", "checkout -bfix origin/main", "checkout --detach origin/main",
                    "checkout --track origin/x"])

    def test_autostash(self):
        self.check({"pull --rebase --autostash": "git pull --autostash", "rebase --autostash main": "git rebase --autostash"},
                   ["pull --ff-only", "pull -q --ff-only origin main", "merge --ff-only origin/main", "fetch origin",
                    "worktree add /w/x", "push", ""])

    def test_stash_message(self):
        self.check({"stash -m wip": "git stash push", "stash -u -m wip": "git stash push",
                    "stash --message wip": "git stash push", "stash -m list": "git stash push",
                    "stash -- a.md": "git stash push"}, [])

    def test_stash_actions(self):
        self.check({"stash save wip": "git stash save", "stash branch x": "git stash branch",
                    "stash create": "git stash create", "stash store abc": "git stash store",
                    "stash $": "git stash $"},
                   ["stash list -p"])

    def test_option_values(self):
        self.check({"clean -f --exclude -n": "git clean",
                    "restore --source --staged a.md": "git restore"},
                   ["checkout --conflict merge main", "checkout --conflict=merge main"])


if __name__ == "__main__":
    unittest.main()
