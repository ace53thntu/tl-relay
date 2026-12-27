import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import red_fixture

SOURCE, TEST = "src/total.ts", "src/total.test.ts"


class RedCheckMarkTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = red_fixture.RedRepo(temp.name)
        self.base = self.repo.git("rev-parse", "HEAD")

    def mark(self, code, result):
        actual, out = self.repo.check("mark", "--base", self.base)
        self.assertEqual((actual, out.get("result")), (code, result), out)
        return out

    def test_a_new_test_with_a_stub_is_red(self):
        self.repo.commit({SOURCE: "0", TEST: "adds | src/total.ts | 2"})
        out = self.mark(0, "red")
        self.assertEqual(out["red"], [{"file": TEST, "name": "adds", "error": "AssertionError: expected 0 to be 2"}])

    def test_a_test_of_behaviour_that_exists_is_born_green(self):
        self.repo.commit({SOURCE: "2"})
        self.repo.commit({TEST: "adds | src/total.ts | 2"})
        self.mark(0, "born_green")

    def test_a_test_that_throws_is_not_red_beside_a_red_one(self):
        self.repo.commit({SOURCE: "0", "src/tax.ts": "throw", TEST: "adds | src/total.ts | 2\ntaxes | src/tax.ts | 5"})
        out = self.mark(1, "not_red")
        self.assertEqual(out["problems"], [{"file": TEST, "name": "taxes", "error": "TypeError: total is not a function"}])

    def test_a_test_that_throws_again_in_a_second_mark_is_still_not_red(self):
        self.repo.commit({"src/tax.ts": "throw", TEST: "taxes | src/tax.ts | 5"})
        self.repo.commit({TEST: "taxes | src/tax.ts | 6"})
        self.mark(1, "not_red")

    def test_a_test_that_failed_at_the_base_does_not_count(self):
        for value in ("throw", "4"):
            with self.subTest(value):
                self.setUp()
                self.base = self.repo.commit({"src/tax.ts": value, SOURCE: "0", TEST: "taxes | src/tax.ts | 5"})
                self.repo.commit({TEST: "taxes | src/tax.ts | 5\nadds | src/total.ts | 2"})
                out = self.mark(0, "red")
                self.assertEqual(([row["name"] for row in out["failing_before"]], [row["name"] for row in out["red"]]),
                                 (["taxes"], ["adds"]))

    def test_an_old_failure_does_not_make_a_passing_test_red(self):
        self.base = self.repo.commit({"src/tax.ts": "4", SOURCE: "2", TEST: "taxes | src/tax.ts | 5"})
        self.repo.commit({TEST: "taxes | src/tax.ts | 5\nadds | src/total.ts | 2"})
        self.mark(0, "born_green")

    def test_a_mark_whose_tests_are_all_skipped_is_not_red(self):
        self.repo.commit({SOURCE: "0", TEST: "adds | src/total.ts | skip"})
        self.assertEqual(self.mark(1, "not_red")["problems"], [{"error": "no test ran"}])

    def test_a_file_that_does_not_load_is_not_red(self):
        self.repo.commit({TEST: "adds | src/total.ts | 2"})
        out = self.mark(1, "not_red")
        self.assertEqual(out["problems"], [{"file": TEST, "error": "Cannot find module 'src/total.ts'"}])

    def test_a_mark_may_delete_or_rename_a_test_file(self):
        old = "keeps | src/total.ts | 0\nstays | src/total.ts | 0\nholds | src/total.ts | 0\n"
        self.base = self.repo.commit({SOURCE: "0", "src/old.test.ts": old, "src/gone.test.ts": "goes | src/total.ts | 5"})
        self.repo.commit({"src/old.test.ts": None, "src/gone.test.ts": None, TEST: old + "adds | src/total.ts | 2"})
        self.assertEqual([row["name"] for row in self.mark(0, "red")["red"]], ["adds"])

    def test_a_test_that_failed_at_the_base_under_another_path_does_not_count(self):
        old = "keeps | src/total.ts | 0\nstays | src/total.ts | 0\nfails | src/total.ts | 9\n"
        self.base = self.repo.commit({SOURCE: "0", "src/old.test.ts": old})
        self.repo.commit({"src/old.test.ts": None, TEST: old})
        self.assertEqual([row["name"] for row in self.mark(0, "born_green")["failing_before"]], ["fails"])

    def test_a_file_that_the_profile_skipped_at_the_base_does_not_run_there(self):
        self.base = self.repo.commit({SOURCE: "0", "src/total.integration.test.ts": "adds | src/total.ts | 2"})
        self.repo.commit({"src/total.integration.test.ts": None, TEST: "adds | src/total.ts | 2"})
        out = self.mark(0, "red")
        self.assertEqual(([row["name"] for row in out["red"]], out["failing_before"]), (["adds"], []))

    def test_the_base_itself_is_no_red_mark(self):
        self.base = self.repo.commit({SOURCE: "0", TEST: "adds | src/total.ts | 2"})
        self.assertEqual(self.mark(1, "not_red")["problems"], [{"error": "HEAD is the base, so no red mark is committed"}])

    def test_a_mark_whose_tests_all_failed_before_is_not_red(self):
        self.base = self.repo.commit({SOURCE: "0", TEST: "adds | src/total.ts | 2"})
        self.repo.commit({TEST: "adds | src/total.ts | 3\nlater | src/total.ts | skip"})
        out = self.mark(1, "not_red")
        self.assertEqual(out["problems"], [{"error": "every test that ran failed at the base"}])
        self.assertEqual([row["name"] for row in out["failing_before"]], ["adds"])

    def test_a_commit_that_is_no_red_mark(self):
        self.repo.commit({SOURCE: "0"})
        for files, text in (({SOURCE: "1", TEST: "adds | src/total.ts | 2"}, SOURCE), ({SOURCE: None, TEST: "a | README.md | b"}, SOURCE),
                            ({"docs/a.md": "a"}, "no test file")):
            with self.subTest(files):
                self.repo.commit(files)
                self.assertIn(text, self.mark(1, "not_red")["problems"][0]["error"])

    def test_a_mark_with_only_integration_tests_is_unchecked(self):
        self.repo.commit({"src/total.integration.test.ts": "adds | src/total.ts | 2"})
        self.assertEqual(self.mark(3, "unchecked")["not_run"], ["src/total.integration.test.ts"])

    def test_a_skipped_test_is_listed_beside_a_red_one(self):
        self.repo.commit({SOURCE: "0", TEST: "adds | src/total.ts | 2\nlater | src/total.ts | skip"})
        self.assertEqual(self.mark(0, "red").get("skipped"), [{"file": TEST, "name": "later"}])

    def test_a_subfolder_as_worktree_is_an_error(self):
        self.repo.commit({SOURCE: "2"})
        self.repo.path = self.repo.path / "src"
        self.assertIn("top folder", self.mark(2, "error")["message"])
        code, out = self.repo.check("task", "--base", self.base)
        self.assertEqual((code, out.get("verdict")), (2, "error"))

    def test_an_unexpected_exception_is_an_error(self):
        self.repo.commit({SOURCE: "0", TEST: "adds | src/total.ts | 2"})
        self.repo.write_profile(command=["bad\0name", "{report}", "{files}"])
        self.assertIn("message", self.mark(2, "error"))

    def test_a_wrong_profile_is_an_error(self):
        self.repo.write_profile(runner="jest")
        self.assertIn("jest", self.mark(2, "error")["message"])


if __name__ == "__main__":
    unittest.main()
