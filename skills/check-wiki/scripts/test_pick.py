import os
import subprocess
import sys
import tempfile
import unittest

PICK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pick.py")


class PickTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.hub = os.path.join(tmp.name, "hub")
        self.held = os.path.join(tmp.name, "held.txt")
        os.makedirs(self.hub)
        self.git("init", "-q", "-b", "main")
        self.page("a.md", "2027-01-01")
        self.page("deep/b.md", "2027-01-02")
        self.page("c.md", "2027-01-03")
        self.page("index.md", None)
        self.commit()
        self.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args):
        subprocess.run(["git", "-C", self.hub, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false", *args],
                       check=True, capture_output=True)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def page(self, name, stale):
        path = os.path.join(self.hub, "wiki", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as out:
            out.write("---\ntype: Domain\n%s---\n\ntext\n" % ("stale_after: %s\n" % stale if stale else ""))

    def pick(self, count="10"):
        run = subprocess.run([sys.executable, PICK, self.hub, self.held, count], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        return run.stdout.splitlines()

    def hold(self, text):
        with open(self.held, "w", encoding="utf-8") as out:
            out.write(text)

    def test_earliest_first_up_to_count_without_held_file(self):
        self.assertEqual(self.pick("2"), ["check 2027-01-01 a.md", "check 2027-01-02 deep/b.md"])

    def test_held_page_and_pattern_free_their_slot(self):
        self.hold("a.md 2026-12-01 needs a login\ndeep/* 2026-12-01 generated\n\n")
        self.assertEqual(self.pick("1"), ["check 2027-01-03 c.md"])

    def test_page_changed_on_an_unmerged_batch_is_pending(self):
        self.git("switch", "-qc", "wiki-check-2026-12-20")
        self.page("a.md", "2027-06-01")
        self.commit()
        self.git("switch", "-q", "main")
        self.assertEqual(self.pick("1"), ["pending wiki-check-2026-12-20 a.md", "check 2027-01-02 deep/b.md"])

    def test_page_of_the_hub_worktree_is_read(self):
        self.page("c.md", "2026-12-01")
        self.assertEqual(self.pick("1"), ["check 2026-12-01 c.md"])


if __name__ == "__main__":
    unittest.main()
