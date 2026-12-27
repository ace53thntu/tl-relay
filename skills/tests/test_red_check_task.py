import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import red_fixture

SOURCE, TEST, INTEGRATION = "src/total.ts", "src/total.test.ts", "src/total.integration.test.ts"
ADDS, DROPS = "adds | src/total.ts | 2", "drops | src/drop.ts | 1"


class RedCheckTaskTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = red_fixture.RedRepo(temp.name)
        self.base = self.repo.git("rev-parse", "HEAD")

    def start(self, files):
        self.base = self.repo.commit(files)

    def task(self, code, verdict, *reasons, args=()):
        actual, out = self.repo.check("task", "--base", self.base, *args)
        self.assertEqual((actual, out.get("verdict"), out.get("reasons", [])), (code, verdict, list(reasons)), out)
        return out

    def names(self, out, key):
        return [row["name"] for row in out[key]]

    def test_a_red_mark_and_then_the_code_is_proven(self):
        mark = self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        out = self.task(0, "proven")
        self.assertEqual((out["marks"], self.names(out, "red"), out["source_files"]), ([mark], ["adds"], [SOURCE]))

    def test_two_cycles_in_one_test_file_are_proven(self):
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        self.repo.commit({"src/drop.ts": "0", TEST: ADDS + "\n" + DROPS})
        self.repo.commit({"src/drop.ts": "1"})
        out = self.task(0, "proven")
        self.assertEqual((self.names(out, "red"), out["born_green"]), (["adds", "drops"], []))

    def test_an_edited_old_test_can_be_the_red_test(self):
        self.start({SOURCE: "1", TEST: "adds | src/total.ts | 1"})
        self.repo.commit({TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        self.assertEqual(self.names(self.task(0, "proven"), "red"), ["adds"])

    def test_a_boundary_case_beside_a_red_test_is_born_green(self):
        self.start({"src/drop.ts": "1"})
        self.repo.commit({SOURCE: "0", TEST: ADDS + "\n" + DROPS})
        self.repo.commit({SOURCE: "2"})
        self.assertEqual(self.names(self.task(0, "proven"), "born_green"), ["drops"])

    def test_code_and_test_in_one_commit_hold_no_mark(self):
        self.start({SOURCE: "1"})
        self.repo.commit({SOURCE: "2", TEST: ADDS})
        self.task(1, "failed", "no_mark", "no_red", "unproven")

    def test_code_first_and_the_test_after_it_is_no_red(self):
        self.repo.commit({SOURCE: "2"})
        self.repo.commit({TEST: ADDS})
        self.assertEqual(self.names(self.task(1, "failed", "no_red"), "born_green"), ["adds"])

    def test_a_wrong_expectation_that_is_corrected_later_is_no_red(self):
        self.repo.commit({SOURCE: "2"})
        self.repo.commit({TEST: "adds | src/total.ts | 9"})
        self.repo.commit({TEST: ADDS})
        self.assertEqual(self.names(self.task(1, "failed", "no_red"), "born_green"), ["adds"])

    def test_an_old_test_left_stale_by_the_code_is_no_red(self):
        self.start({SOURCE: "1", TEST: "adds | src/total.ts | 1"})
        self.repo.commit({SOURCE: "2"})
        self.repo.commit({TEST: "adds | src/total.ts | 1\n" + DROPS.replace("src/drop.ts | 1", "src/total.ts | 2")})
        self.repo.commit({TEST: ADDS + "\n" + DROPS.replace("src/drop.ts | 1", "src/total.ts | 2")})
        self.task(1, "failed", "no_red")

    def test_a_test_that_only_threw_is_unproven_beside_a_red_one(self):
        self.repo.commit({SOURCE: "0", "src/drop.ts": "throw", TEST: ADDS + "\n" + DROPS})
        self.repo.commit({SOURCE: "2", "src/drop.ts": "1"})
        self.assertEqual(self.task(1, "failed", "unproven")["unproven"],
                         [{"file": TEST, "name": "drops", "error": "TypeError: total is not a function"}])

    def test_a_test_whose_file_did_not_load_is_unproven(self):
        self.repo.commit({TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        out = self.task(1, "failed", "no_red", "unproven")
        self.assertEqual(out["unproven"][0]["error"], "Cannot find module 'src/total.ts'")

    def test_a_second_mark_repairs_a_test_that_threw(self):
        self.repo.commit({SOURCE: "throw", TEST: ADDS})
        self.repo.commit({SOURCE: None, TEST: None})
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        self.task(0, "proven")

    def test_a_test_added_with_the_code_is_unproven(self):
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2", "src/drop.ts": "1", TEST: ADDS + "\n" + DROPS})
        self.assertEqual(self.names(self.task(1, "failed", "unproven"), "unproven"), ["drops"])

    def test_a_test_that_fails_at_the_end_is_not_green(self):
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "3"})
        self.assertEqual(self.names(self.task(1, "failed", "not_green"), "not_green"), ["adds"])

    def test_a_test_that_failed_before_the_task_changes_no_verdict(self):
        self.start({"src/drop.ts": "0", TEST: DROPS})
        self.repo.commit({SOURCE: "0", TEST: ADDS + "\n" + DROPS})
        self.repo.commit({SOURCE: "2"})
        out = self.task(0, "proven")
        self.assertEqual((self.names(out, "failing_before"), out["not_green"]), (["drops"], []))

    def test_a_red_test_that_is_gone_or_skipped_at_the_end_proves_nothing(self):
        for text in (DROPS, "adds | src/total.ts | skip\n" + DROPS):
            with self.subTest(text):
                self.setUp()
                self.start({"src/drop.ts": "1"})
                self.repo.commit({SOURCE: "0", TEST: ADDS + "\n" + DROPS})
                self.repo.commit({SOURCE: "2", TEST: text})
                self.assertEqual(self.names(self.task(1, "failed", "no_red"), "born_green"), ["drops"])

    def test_a_deleted_integration_test_does_not_soften_the_verdict(self):
        self.start({INTEGRATION: ADDS})
        self.repo.commit({SOURCE: "2", INTEGRATION: None})
        self.repo.commit({TEST: ADDS})
        self.assertEqual(self.task(1, "failed", "no_red")["not_run"], [])

    def test_a_task_with_unit_and_integration_tests_lists_the_file_it_did_not_run(self):
        self.repo.commit({SOURCE: "0", TEST: ADDS, INTEGRATION: ADDS, "test/helper.ts": "x"})
        self.repo.commit({SOURCE: "2"})
        self.assertEqual(self.task(0, "proven")["not_run"], [INTEGRATION])

    def test_a_task_with_only_integration_tests_is_unchecked(self):
        self.repo.commit({SOURCE: "0", INTEGRATION: ADDS})
        self.repo.commit({SOURCE: "2"})
        self.task(3, "unchecked")

    def test_a_skip_in_a_later_cycle_does_not_undo_a_born_green_test(self):
        self.start({"src/drop.ts": "1"})
        self.repo.commit({SOURCE: "0", TEST: ADDS + "\n" + DROPS})
        self.repo.commit({SOURCE: "2"})
        third = "\nthird | src/third.ts | 5"
        self.repo.commit({"src/third.ts": "0", TEST: "adds | src/total.ts | skip\ndrops | src/drop.ts | skip" + third})
        self.repo.commit({"src/third.ts": "5", TEST: ADDS + "\n" + DROPS + third})
        out = self.task(0, "proven")
        self.assertEqual((self.names(out, "red"), self.names(out, "born_green")), (["adds", "third"], ["drops"]))

    def test_a_new_file_in_the_commit_that_corrects_a_test_is_no_code_change(self):
        self.repo.commit({SOURCE: "2"})
        self.repo.commit({TEST: "adds | src/total.ts | 9"})
        self.repo.commit({"src/drop.ts": "1", TEST: ADDS})
        self.task(1, "failed", "no_red")

    def test_a_mark_that_changes_only_a_helper_is_unchecked_and_listed(self):
        self.repo.commit({SOURCE: "0", "test/cases.ts": "x"})
        self.start({TEST: "keeps | README.md | shop"})
        self.repo.commit({"test/cases.ts": "y"})
        code, out = self.repo.check("mark", "--base", self.base)
        self.assertEqual((code, out.get("result"), out.get("not_run")), (3, "unchecked", ["test/cases.ts"]))
        self.repo.commit({SOURCE: "2"})
        self.assertEqual(self.task(3, "unchecked")["not_run"], ["test/cases.ts"])

    def test_a_file_that_never_loaded_changes_no_verdict(self):
        self.start({"src/drop.test.ts": "drops | src/gone.ts | 1"})
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2", "src/drop.test.ts": "drops | src/gone.ts | 2"})
        self.assertEqual(self.task(0, "proven")["failing_before"], [{"file": "src/drop.test.ts"}])

    def test_an_old_test_that_threw_without_a_message_is_unproven(self):
        self.repo.runner.write_text(red_fixture.FAKE_VITEST.replace('["TypeError: total is not a function"]', "[None]"))
        self.start({"src/drop.ts": "1", TEST: DROPS})
        self.repo.commit({SOURCE: "0", "src/tax.ts": "throw", TEST: ADDS + "\ndrops | src/tax.ts | 1"})
        self.repo.commit({SOURCE: "2", "src/tax.ts": "1"})
        self.assertEqual(self.names(self.task(1, "failed", "unproven"), "unproven"), ["drops"])

    def test_a_task_without_source_changes_is_exempt(self):
        self.repo.commit({"docs/a.md": "a", "src/types.d.ts": "x", TEST: "a | README.md | b"})
        self.assertEqual(self.task(0, "exempt")["reason"], "no changed source file")

    def test_a_declared_exemption_lists_the_source_files(self):
        self.start({SOURCE: "2", "src/drop.ts": "1"})
        self.repo.commit({SOURCE: None, "src/sum.ts": "2"})
        out = self.task(0, "exempt", args=("--exempt", "rename only"))
        self.assertEqual((out["reason"], out["source_files"]), ("rename only", ["src/sum.ts", SOURCE]))

    def test_a_renamed_test_file_keeps_its_old_names_and_its_red_run(self):
        old = "keeps | src/drop.ts | 1\nstays | src/drop.ts | 1\nholds | src/drop.ts | 1\n"
        self.start({"src/drop.ts": "1", "src/old.test.ts": old})
        self.repo.commit({SOURCE: "0", "src/old.test.ts": old + ADDS})
        self.repo.commit({SOURCE: "2", "src/old.test.ts": None, TEST: old + ADDS})
        out = self.task(0, "proven")
        self.assertEqual((self.names(out, "red"), out["born_green"], out["changed_test_lines"]), (["adds"], [], []))

    def test_a_renamed_file_that_the_profile_skipped_at_the_base_does_not_run_there(self):
        self.start({SOURCE: "0", INTEGRATION: ADDS})
        self.repo.commit({INTEGRATION: None, TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        self.assertEqual(self.names(self.task(0, "proven"), "red"), ["adds"])

    def test_a_line_that_changed_after_the_red_run_is_listed(self):
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "3", TEST: "adds | src/total.ts | 3"})
        self.assertEqual(self.task(0, "proven")["changed_test_lines"], [{"file": TEST, "line": 1, "text": ADDS}])

    def test_an_old_test_edited_with_the_code_is_listed(self):
        self.start({"src/drop.ts": "1", "src/drop.test.ts": DROPS})
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2", "src/drop.ts": "3", "src/drop.test.ts": "drops | src/drop.ts | 3"})
        self.assertEqual(self.task(0, "proven")["changed_test_lines"],
                         [{"file": "src/drop.test.ts", "line": 1, "text": DROPS}])

    def test_a_deleted_test_file_is_listed(self):
        self.start({"src/drop.ts": "1", "src/drop.test.ts": DROPS})
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2", "src/drop.test.ts": None})
        self.assertEqual(self.task(0, "proven")["changed_test_lines"],
                         [{"file": "src/drop.test.ts", "line": 1, "text": DROPS}])

    def test_each_commit_that_weakens_a_test_is_listed(self):
        drop, seven = {"src/drop.ts": "1", "src/drop.test.ts": DROPS}, "drops | src/drop.ts | 7"
        grown = DROPS + "\n" + "".join(f"n{n} | src/drop.ts | 1\n" for n in range(12))
        for name, start, steps, expected in (
                ("a test that the mark added is deleted", {"src/drop.ts": "1"},
                 [{SOURCE: "0", TEST: ADDS, "src/drop.test.ts": DROPS}, {SOURCE: "2", "src/drop.test.ts": None}], [(1, DROPS)]),
                ("an edit of the mark is undone", drop,
                 [{SOURCE: "0", TEST: ADDS, "src/drop.test.ts": seven}, {SOURCE: "2", "src/drop.test.ts": DROPS}], [(1, DROPS), (1, seven)]),
                ("a line of a later mark is changed", {"src/other.ts": "1"},
                 [{SOURCE: "0", TEST: ADDS}, {SOURCE: "2"}, {"src/drop.ts": "0", TEST: ADDS + "\n" + DROPS},
                  {"src/drop.ts": "7", TEST: ADDS + "\n" + seven}], [(2, DROPS)]),
                ("a line is changed before the first mark", drop,
                 [{"src/drop.ts": "7", "src/drop.test.ts": seven}, {SOURCE: "0", "src/drop.test.ts": seven + "\n" + ADDS}, {SOURCE: "2"}], [(1, DROPS)]),
                ("a test moves to a name that is no test", drop,
                 [{SOURCE: "0", TEST: ADDS}, {SOURCE: "2", "src/drop.test.ts": None, "src/drop.test.ts.bak": DROPS}], [(1, DROPS)]),
                ("a grown file is renamed and cut", drop,
                 [{SOURCE: "0", TEST: ADDS, "src/drop.test.ts": grown}, {SOURCE: "2", "src/drop.test.ts": None, "src/new.test.ts": grown.replace("n11 | src/drop.ts | 1\n", "")}], [(13, "n11 | src/drop.ts | 1")])):
            with self.subTest(name):
                self.setUp()
                self.start(start)
                for step in steps:
                    self.repo.commit(step)
                rows = self.task(0, "proven")["changed_test_lines"]
                self.assertEqual([(row["line"], row["text"]) for row in rows], expected)

    def test_a_long_or_binary_line_stays_short(self):
        self.start({"test/logo.png": "a\0b\nc", "test/long.json": "x" * 5000})
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2", "test/logo.png": None, "test/long.json": None})
        self.assertEqual([(row["file"], row["text"]) for row in self.task(0, "proven")["changed_test_lines"]],
                         [("test/logo.png", "binary file"), ("test/long.json", "x" * 300)])

    def test_errors(self):
        self.repo.commit({SOURCE: "silent", TEST: ADDS})
        self.assertIn("no report", self.task(2, "error")["message"])
        self.base = "no-such-commit"
        self.task(2, "error")
        self.base = self.repo.git("commit-tree", "HEAD^{tree}", "-m", "unrelated")
        self.assertIn("ancestor", self.task(2, "error")["message"])

    def test_the_worktree_stays_as_it_is(self):
        self.repo.commit({SOURCE: "0", TEST: ADDS})
        self.repo.commit({SOURCE: "2"})
        (self.repo.path / SOURCE).write_text("9")
        before = self.repo.git("status", "--porcelain")
        self.task(0, "proven")
        self.assertEqual(self.repo.git("status", "--porcelain"), before)


if __name__ == "__main__":
    unittest.main()
