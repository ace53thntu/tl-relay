import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import red_fixture

sys.path.insert(0, str(red_fixture.SCRIPTS))
import red_profile
import red_run

TEST = "src/total.test.ts"


class RedRunTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = red_fixture.RedRepo(temp.name)
        self.worktree = str(self.repo.path)

    def run_tests(self, commit, files, **options):
        return red_run.run_tests(self.worktree, commit, files, red_profile.load(str(self.repo.profile)), **options)

    def test_runs_the_named_commit_and_not_the_worktree(self):
        old = self.repo.commit({"src/total.ts": "1", TEST: "adds | src/total.ts | 2"})
        self.repo.commit({"src/total.ts": "2"})
        (self.repo.path / "src/total.ts").write_text("throw")
        self.assertEqual([(c.file, c.name, c.outcome) for c in self.run_tests(old, [TEST]).cases],
                         [(TEST, "adds", "assertion")])
        self.assertEqual([c.outcome for c in self.run_tests("HEAD", [TEST]).cases], ["passed"])
        self.assertEqual((self.repo.path / "src/total.ts").read_text(), "throw")

    def test_the_copy_reaches_node_modules_and_goes_away(self):
        self.repo.commit({".gitignore": "node_modules", TEST: "adds | node_modules/lib.ts | 2"})
        modules = self.repo.path / "node_modules"
        modules.mkdir()
        (modules / "lib.ts").write_text("2")
        scratch = self.repo.temp / "scratch"
        scratch.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(scratch)):
            self.assertEqual([c.outcome for c in self.run_tests("HEAD", [TEST]).cases], ["passed"])
        self.assertEqual(os.listdir(scratch), [])
        self.assertEqual(os.listdir(modules), ["lib.ts"])

    def test_git_variables_of_the_caller_do_not_count(self):
        self.repo.commit({"src/total.ts": "2", TEST: "adds | src/total.ts | 2"})
        with mock.patch.dict(os.environ, {"GIT_DIR": "/nowhere", "GIT_WORK_TREE": "/nowhere"}):
            self.assertEqual([c.outcome for c in self.run_tests("HEAD", [TEST]).cases], ["passed"])

    def test_no_files_means_no_run(self):
        self.assertEqual(tuple(self.run_tests("no-such-commit", [])), ([], {}))

    def test_a_run_past_its_time_limit_raises(self):
        self.repo.commit({"src/total.ts": "hang", TEST: "adds | src/total.ts | 2"})
        with self.assertRaisesRegex(red_run.RunError, "time limit"):
            self.run_tests("HEAD", [TEST], time_limit=1.0)

    def test_a_runner_without_a_report_raises_with_its_output(self):
        self.repo.commit({"src/total.ts": "silent", TEST: "adds | src/total.ts | 2"})
        with self.assertRaisesRegex(red_run.RunError, "no report today"):
            self.run_tests("HEAD", [TEST])

    def test_a_file_that_the_report_leaves_out_raises(self):
        self.repo.commit({TEST: ""})
        with self.assertRaisesRegex(red_run.RunError, TEST):
            self.run_tests("HEAD", [TEST])

    def test_a_missing_runner_and_an_unknown_commit_raise(self):
        self.repo.commit({TEST: "adds | src/total.ts | 2"})
        with self.assertRaisesRegex(red_run.RunError, "git archive"):
            self.run_tests("no-such-commit", [TEST])
        self.repo.write_profile(command=["/no/such/runner", "{report}", "{files}"])
        with self.assertRaisesRegex(red_run.RunError, "cannot start"):
            self.run_tests("HEAD", [TEST])

    def test_changed_splits_a_rename_and_renames_pairs_it(self):
        text = "adds | src/total.ts | 2\ntakes off | src/total.ts | 2\n"
        old = self.repo.commit({TEST: text, "src/total.ts": "1", "src/gone.ts": "1"})
        new = self.repo.commit({TEST: None, "src/sum é.test.ts": text, "src/total.ts": "2", "src/gone.ts": None})
        self.assertEqual(red_run.changed(self.worktree, old, new),
                         {TEST: "D", "src/sum é.test.ts": "A", "src/total.ts": "M", "src/gone.ts": "D"})
        self.assertEqual(red_run.renames(self.worktree, old, new), {TEST: "src/sum é.test.ts"})
        self.assertEqual(red_run.changed(self.worktree, new, new), {})

    def test_file_lines(self):
        commit = self.repo.commit({"src/a[1].ts": "one\ntwo\n"})
        self.assertEqual(red_run.file_lines(self.worktree, commit, "src/a[1].ts"), ["one", "two"])
        self.assertEqual(red_run.file_lines(self.worktree, commit, "src/none.ts"), [])


if __name__ == "__main__":
    unittest.main()
