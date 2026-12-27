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

    def test_a_wrong_profile_is_an_error(self):
        self.repo.write_profile(runner="jest")
        self.assertIn("jest", self.mark(2, "error")["message"])


if __name__ == "__main__":
    unittest.main()
