import sys
import tempfile
import unittest

from merge_fixture import MergeRepo


class MergeGateCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = MergeRepo(temp.name)

    def refused(self, *needles, command="check"):
        code, result = self.repo.gate(command)
        self.assertEqual((code, result.get("verdict")), (1, "refused"), result)
        for needle in needles:
            self.assertTrue(any(needle in reason for reason in result["reasons"]), (needle, result["reasons"]))
        self.assertIsNone(self.repo.merge_args())
        return result["reasons"]


class StaticConditionsTest(MergeGateCase):
    def test_a_reviewed_change_in_a_listed_repository_passes(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        head = self.repo.open_pr()
        self.assertEqual(self.repo.gate(), (0, {"verdict": "pass", "repo": "shop", "head": head, "reasons": []}))

    def test_an_unlisted_repository_is_refused(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        for changes in ({"repo": "payments"}, {"approve": "gates"}):
            with self.subTest(changes):
                self.repo.write_config(**changes)
                self.refused("autonomy does not let the agent merge in shop")

    def test_protected_and_evaluated_paths_are_refused(self):
        self.repo.commit({"guard/a.py": "1\n", "skills/x/SKILL.md": "# x\n", "src/app.py": "print(2)\n"})
        self.repo.open_pr()
        reasons = self.refused("protected path: guard/a.py", "no behaviour PASS: skills/x/SKILL.md")
        self.assertEqual(len(reasons), 2)

    def test_a_protected_file_that_moves_away_is_refused(self):
        self.repo.advance_main({"guard/a.py": "1\n" * 20})
        self.repo.git("rebase", "-q", "main")
        (self.repo.path / "guard/a.py").rename(self.repo.path / "src/a.py")
        self.repo.commit({})
        self.repo.open_pr(base=self.repo.git("rev-parse", "main"))
        self.refused("protected path: guard/a.py")

    def test_a_submodule_the_branch_marks_ignored_is_still_a_change(self):
        self.repo.commit({".gitmodules": '[submodule "d"]\n\tpath = guard/dep\n\turl = ../dep\n\tignore = all\n'})
        self.repo.git("update-index", "--add", "--cacheinfo", "160000,%s,guard/dep" % self.repo.base)
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.open_pr()
        self.refused("protected path: guard/dep")

    def test_the_pull_request_state_counts(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        for changes, needle in (({"state": "CLOSED"}, "not open"), ({"isDraft": True}, "not open"),
                                ({"baseRefName": "release/1"}, "targets release/1"),
                                ({"headRefOid": "0" * 40}, "head is not the worktree HEAD")):
            with self.subTest(needle):
                self.repo.open_pr(**changes)
                self.refused(needle)

    def test_a_config_from_the_branch_under_test_is_an_error(self):
        self.repo.config = self.repo.path / "config.yaml"
        self.repo.write_config()
        self.repo.commit({})
        self.repo.open_pr()
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"))
        self.assertIn("inside the worktree", result["reasons"][0])

    def test_github_checks_must_be_green(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        green = [{"name": "a", "status": "COMPLETED", "conclusion": "SUCCESS"}, {"name": "b", "conclusion": "SKIPPED"},
                 {"context": "c", "state": "SUCCESS"}]
        self.repo.open_pr(statusCheckRollup=green)
        self.assertEqual(self.repo.gate()[0], 0)
        for check in ({"name": "unit", "status": "COMPLETED", "conclusion": "FAILURE"},
                      {"name": "unit", "status": "IN_PROGRESS", "conclusion": ""},
                      {"context": "unit", "state": "PENDING"}):
            with self.subTest(check):
                self.repo.open_pr(statusCheckRollup=green + [check])
                self.refused("GitHub check not green: unit")


class ReviewRecordTest(MergeGateCase):
    def test_a_commit_after_the_review_is_refused(self):
        reviewed = self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.commit({"src/app.py": "print(3)\n"})
        self.repo.open_pr()
        text = self.repo.record.read_text().replace(self.repo.git("rev-parse", "HEAD"), reviewed)
        self.repo.record.write_text(text)
        self.refused("the review record covers another change")

    def test_a_clean_rebase_keeps_the_review(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        record = self.repo.record.read_text()
        self.repo.advance_main({"notes/b.md": "two\n"})
        self.refused("not rebased on main")
        self.repo.git("rebase", "-q", "main")
        self.repo.open_pr()
        self.repo.record.write_text(record)
        self.assertEqual(self.repo.gate()[0], 0)

    def test_a_document_record_covers_documents_only(self):
        self.repo.commit({"notes/b.md": "x\n", "notes/b.html": "x\n", "notes/b.extras.json": "{}\n"})
        self.repo.open_pr(kind="doc-review")
        self.assertEqual(self.repo.gate()[0], 0)
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(kind="doc-review")
        self.refused("a doc-review record covers documents only")

    def test_a_record_of_an_unknown_kind_is_an_error(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(kind="looks-fine")
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"))
        self.assertIsNone(self.repo.merge_args())

    def test_a_record_that_names_a_moving_commit_is_an_error(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        head = self.repo.open_pr()
        text = self.repo.record.read_text()
        for name in ("HEAD", "topic", "--output=x"):
            with self.subTest(name):
                self.repo.record.write_text(text.replace(head, name))
                code, result = self.repo.gate()
                self.assertEqual((code, result.get("verdict")), (2, "error"), result)


if __name__ == "__main__":
    unittest.main()
