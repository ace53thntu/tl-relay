import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from merge_fixture import SCRIPTS, MergeRepo

sys.path.insert(0, str(SCRIPTS))
import merge_config
import merge_gate
import merge_git

GH_SPY = """import json, os, sys
with open(CALLS, "a") as log:
    log.write(json.dumps([sys.argv[1:], os.environ.get("GH_REPO"), os.environ.get("GH_HOST")]) + chr(10))
"""


class MergeGateCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.repo = MergeRepo(temp.name)

    def borrowed(self, path):
        folder = self.repo.temp / "borrowed"
        folder.mkdir()
        merge_git.borrow(str(path), str(folder / "shop"))
        return str(folder / "shop")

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


class ReviewedChangeTest(MergeGateCase):
    def open_pr_reviewed_at(self, reviewed, base=None):
        self.repo.open_pr(base=base)
        record = json.loads(self.repo.record.read_text())
        record["head"] = reviewed
        self.repo.record.write_text(json.dumps(record))

    def test_colour_settings_do_not_hide_a_later_commit(self):
        reviewed = self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.commit({"src/app.py": "print(3)\n"})
        self.open_pr_reviewed_at(reviewed)
        for key in ("color.ui", "color.diff"):
            with self.subTest(key):
                self.repo.git("config", key, "always")
                self.refused("the review record covers another change")
                self.repo.git("config", "--unset", key)

    def test_a_submodule_log_setting_does_not_hide_a_later_commit(self):
        self.repo.git("config", "diff.submodule", "log")
        (self.repo.path / "src/app.py").write_text("print(2)\n")
        (self.repo.path / "a.txt").write_text("first\n")
        self.repo.git("add", "a.txt", "src/app.py")
        self.repo.git("update-index", "--add", "--cacheinfo", "160000,%s,b-dep" % self.repo.base)
        self.repo.git("commit", "-q", "-m", "change")
        reviewed = self.repo.git("rev-parse", "HEAD")
        (self.repo.path / "src/app.py").write_text("print(3)\n")
        self.repo.git("add", "src/app.py")
        self.repo.git("commit", "-q", "-m", "change")
        self.open_pr_reviewed_at(reviewed)
        self.refused("the review record covers another change")

    def test_an_edit_moved_to_an_identical_block_is_another_change(self):
        block = "a\nb\nc\nvalue = 1\nd\ne\nf\n"
        edited = block.replace("value = 1", "value = 2")
        main = self.repo.advance_main({"src/blocks.py": block * 2})
        self.repo.git("rebase", "-q", "main")
        reviewed = self.repo.commit({"src/blocks.py": edited + block})
        self.repo.commit({"src/blocks.py": block + edited})
        self.open_pr_reviewed_at(reviewed, base=main)
        self.refused("the review record covers another change")

    def test_a_change_after_a_nul_byte_is_another_change(self):
        lead = "x\n" * 5000
        reviewed = self.repo.commit({"src/data.txt": lead + "a\0reviewed\n"})
        self.repo.commit({"src/data.txt": lead + "a\0unreviewed\n"})
        self.open_pr_reviewed_at(reviewed)
        self.refused("the review record covers another change")

    def test_a_branch_name_is_not_a_commit_id(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        head = self.repo.open_pr()
        text = self.repo.record.read_text()
        for name in ("abcdef1", "a" * 64):
            with self.subTest(name):
                self.repo.git("branch", name)
                self.repo.record.write_text(text.replace(head, name))
                code, result = self.repo.gate()
                self.assertEqual((code, result.get("verdict")), (2, "error"), result)

    def test_a_replace_ref_does_not_change_what_the_gate_reads(self):
        reviewed = self.repo.commit({"src/app.py": "print(2)\n"})
        head = self.repo.commit({"guard/a.py": "1\n"})
        self.open_pr_reviewed_at(reviewed)
        self.repo.git("replace", head, reviewed)
        self.refused("protected path: guard/a.py", "the review record covers another change")

    def test_a_resolved_conflict_is_another_change(self):
        reviewed = self.repo.commit({"src/app.py": "print(2)\n"})
        main = self.repo.advance_main({"src/app.py": "print(9)\n"})
        self.repo.git("reset", "-q", "--hard", main)
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.open_pr_reviewed_at(reviewed)
        self.refused("the review record covers another change")

    def test_a_record_base_that_does_not_exist_is_an_error(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(base="0" * 40)
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)


class OtherRepositoryTest(MergeGateCase):
    def test_gh_reads_the_repository_of_origin(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        fake = self.repo.temp / "bin" / "fake_gh.py"
        fake.write_text(f"CALLS = {str(self.repo.state) + '.calls'!r}\n{GH_SPY}{fake.read_text()}")
        self.repo.env.update(GH_REPO="other/shop", GH_HOST="other.example")
        self.assertEqual(self.repo.gate()[0], 0)
        calls = (self.repo.temp / "gh.json.calls").read_text().splitlines()
        args, repo, host = json.loads(calls[0])
        self.assertEqual((repo, host), (None, None))
        self.assertIn("--repo", args)
        self.assertEqual(args[args.index("--repo") + 1], f"{self.repo.temp.name}/shop")

    def test_the_slug_comes_from_each_form_of_origin(self):
        slug = getattr(merge_git, "slug", None)
        self.assertIsNotNone(slug)
        for url in ("git@alias:owner/shop.git", "https://host.example/owner/shop",
                    "ssh://git@host.example:22/owner/shop.git/", "/srv/owner/shop.git"):
            with self.subTest(url):
                self.repo.git("remote", "set-url", "origin", url)
                self.assertEqual(slug(str(self.repo.path)), "owner/shop")

    def test_a_url_as_the_pull_request_is_an_error(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        done = subprocess.run([sys.executable, str(SCRIPTS / "merge_gate.py"), "check", "--config", str(self.repo.config),
                               "--worktree", str(self.repo.path), "--pr", "https://host.example/other/shop/pull/7",
                               "--record", str(self.repo.record)], capture_output=True, text=True, env=self.repo.env)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("number", json.loads(done.stdout)["reasons"][0])


class ChangedEntryTest(MergeGateCase):
    def test_a_config_link_committed_in_the_worktree_is_an_error(self):
        link = self.repo.path / "config.yaml"
        os.symlink(self.repo.config, link)
        self.repo.commit({})
        self.repo.open_pr()
        self.repo.config = link
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)
        self.assertIn("no symbolic link", result["reasons"][0])

    def test_a_symbolic_link_is_refused(self):
        os.symlink("notes", self.repo.path / "guard")
        self.repo.commit({})
        self.repo.open_pr()
        self.refused("link or submodule: guard")

    def test_a_submodule_is_refused(self):
        self.repo.git("update-index", "--add", "--cacheinfo", "160000,%s,guard" % self.repo.base)
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.open_pr()
        self.refused("link or submodule: guard")

    def test_the_patterns_ignore_letter_case(self):
        blob = self.repo.git("rev-parse", "HEAD:src/app.py")
        for path in ("Guard/a.py", "Skills/x/skill.MD"):
            self.repo.git("update-index", "--add", "--cacheinfo", "100644,%s,%s" % (blob, path))
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.open_pr()
        self.refused("protected path: Guard/a.py", "no behaviour PASS: Skills/x/skill.MD")

    def test_requested_changes_are_refused(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(reviewDecision="CHANGES_REQUESTED")
        self.refused("a reviewer requested changes")


def review(state, login="x"):
    author = None if login is None else {"login": login}
    return {"author": author, "state": state, "submittedAt": "2027-01-01T00:00:00Z"}


class RemovedEntryTest(MergeGateCase):
    def put_on_main(self, add):
        self.repo.git("switch", "-q", "main")
        add()
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.git("push", "-q", "origin", "main")
        self.repo.git("switch", "-q", "topic")
        self.repo.git("rebase", "-q", "main")
        return self.repo.git("rev-parse", "main")

    def add_link(self):
        os.symlink("notes", self.repo.path / "guard")
        self.repo.git("add", "guard")

    def add_submodule(self):
        self.repo.git("update-index", "--add", "--cacheinfo", "160000,%s,guard" % self.repo.base)

    def remove_guard(self):
        self.repo.git("rm", "-q", "--cached", "guard")
        path = self.repo.path / "guard"
        if path.is_symlink():
            path.unlink()
        elif path.is_dir():
            path.rmdir()

    def refused_after_removal(self, add, replacement):
        main = self.put_on_main(add)
        self.remove_guard()
        if replacement:
            (self.repo.path / "guard").write_text("1\n")
            self.repo.git("add", "guard")
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.open_pr(base=main)
        self.refused("link or submodule: guard")

    def test_a_deleted_link_is_refused(self):
        self.refused_after_removal(self.add_link, replacement=False)

    def test_a_link_replaced_by_a_file_is_refused(self):
        self.refused_after_removal(self.add_link, replacement=True)

    def test_a_deleted_submodule_is_refused(self):
        self.refused_after_removal(self.add_submodule, replacement=False)

    def test_a_submodule_replaced_by_a_file_is_refused(self):
        self.refused_after_removal(self.add_submodule, replacement=True)


class MergeDriverTest(MergeGateCase):
    def rebased_over_a_conflict(self, attributes):
        start = self.repo.advance_main({".gitattributes": attributes})
        self.repo.git("rebase", "-q", "main")
        reviewed = self.repo.commit({"lint.txt": "mine\n"})
        self.repo.advance_main({"lint.txt": "theirs\n"})
        self.repo.git("rebase", "-q", "main")
        self.repo.open_pr(base=start)
        record = json.loads(self.repo.record.read_text())
        record["head"] = reviewed
        self.repo.record.write_text(json.dumps(record))
        self.refused("the review record covers another change")

    def test_a_union_merge_is_not_the_reviewed_change(self):
        self.rebased_over_a_conflict("*.txt merge=union\n")

    def test_a_custom_merge_driver_is_not_the_reviewed_change(self):
        self.repo.git("config", "merge.mine.driver", "echo unreviewed > %A")
        self.rebased_over_a_conflict("*.txt merge=mine\n")


class PatternCaseTest(MergeGateCase):
    def refused_path(self, path, protected):
        self.repo.write_config(protected=protected)
        self.repo.commit({path: "1\n"})
        self.repo.open_pr()
        self.refused("protected path: %s" % path)

    def test_a_path_that_matches_as_written_stays_protected_under_a_negation(self):
        self.refused_path("guard/NOTES/a.py", ["guard/**", "!guard/notes/**"])

    def test_a_single_character_pattern_matches_a_sharp_s(self):
        self.refused_path("guard/\u00df.py", ["guard/?.py"])


class RequestedChangesTest(MergeGateCase):
    def open_reviewed_pr(self, reviews):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(reviews=reviews)

    def test_a_standing_request_is_refused(self):
        for reviews in ([review("CHANGES_REQUESTED")],
                        [review("CHANGES_REQUESTED"), review("COMMENTED")],
                        [review("CHANGES_REQUESTED"), review("DISMISSED")],
                        [review("CHANGES_REQUESTED"), review("APPROVED", "y")],
                        [review("CHANGES_REQUESTED", None), review("APPROVED", None)]):
            with self.subTest(reviews=reviews):
                self.repo.git("switch", "-q", "-C", "topic", "main")
                self.open_reviewed_pr(reviews)
                self.refused("a reviewer requested changes")

    def test_a_withdrawn_request_passes(self):
        for reviews in ([review("CHANGES_REQUESTED"), review("APPROVED")],
                        [review("DISMISSED")]):
            with self.subTest(reviews=reviews):
                self.repo.git("switch", "-q", "-C", "topic", "main")
                self.open_reviewed_pr(reviews)
                code, result = self.repo.gate()
                self.assertEqual(code, 0, result)


class ConfigPathTest(MergeGateCase):
    def refused_config(self, config, base=None):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(base=base)
        self.repo.config = pathlib.Path(config)
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)
        self.assertEqual(result["reasons"], ["the config path must hold no symbolic link and no .."])

    def link_on_main(self, target):
        os.symlink(target, self.repo.path / "link")
        main = self.repo.advance_main({})
        self.repo.git("rebase", "-q", "main")
        return main

    def test_a_link_in_the_worktree_followed_by_dots_is_an_error(self):
        target = self.repo.temp / "deep" / "er"
        target.mkdir(parents=True)
        main = self.link_on_main(target)
        self.refused_config(f"{self.repo.path}/link/../../config.yaml", base=main)

    def test_a_chain_of_links_through_the_worktree_is_an_error(self):
        main = self.link_on_main(self.repo.config)
        first = self.repo.temp / "first.yaml"
        os.symlink(self.repo.path / "link", first)
        self.refused_config(first, base=main)

    def test_a_link_outside_the_worktree_is_an_error(self):
        link = self.repo.temp / "link.yaml"
        os.symlink(self.repo.config, link)
        self.refused_config(link)

    def test_a_path_with_dots_is_an_error(self):
        self.refused_config(f"{self.repo.path}/../../config.yaml")


class CommandsTest(MergeGateCase):
    def setUp(self):
        super().setUp()
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def test_each_check_runs_on_the_commit_and_not_on_the_worktree(self):
        self.repo.write_config(checks=[["grep", "-q", "print(2)", "src/app.py"], ["true"]])
        (self.repo.path / "src/app.py").write_text("broken\n")
        self.assertEqual(self.repo.gate()[0], 0)

    def test_a_failed_check_is_refused_with_its_last_line(self):
        self.repo.write_config(checks=[["true"], ["sh", "-c", "echo first; echo 2 tests failed; exit 3"]])
        self.assertEqual(len(self.refused("check failed (3)", "2 tests failed")), 1)

    def test_compare_ignores_old_lines_and_refuses_new_ones(self):
        self.repo.write_config(compare=["sh", "-c", "sed \"s|^|$PWD/|\" lint.txt; exit 1"])
        self.assertEqual(self.repo.gate()[0], 0)
        self.repo.commit({"lint.txt": "old failure\nnew failure\n"})
        self.repo.open_pr()
        self.assertEqual(len(self.refused("new line from compare", "new failure")), 1)

    def test_a_compare_that_fails_without_output_is_refused(self):
        self.repo.write_config(compare=["false"])
        self.refused("compare gave no result")

    def test_a_compare_that_cannot_run_is_refused(self):
        self.repo.write_config(compare=["sh", "scripts/missing.sh"])
        self.refused("compare gave no result")

    def test_a_pull_request_that_changes_during_the_checks_is_refused(self):
        before = self.repo.state.read_text()
        for changes, needle in (({"isDraft": True}, "not open"),
                                ({"statusCheckRollup": [{"name": "unit", "conclusion": "FAILURE"}]}, "not green: unit")):
            with self.subTest(needle):
                self.repo.open_pr(**changes)
                later = self.repo.temp / "later.json"
                later.write_text(self.repo.state.read_text())
                self.repo.state.write_text(before)
                self.repo.write_config(checks=[["cp", str(later), str(self.repo.state)]])
                self.refused(needle)

    def test_the_commands_get_no_github_token(self):
        probe = "import os, sys; sys.exit('GH_TOKEN' in os.environ)"
        self.repo.write_config(checks=[[sys.executable, "-c", probe]])
        self.assertEqual(self.repo.gate()[0], 0)

    def test_the_copies_keep_the_folder_name_and_leave_nothing(self):
        self.repo.write_config(checks=[["sh", "-c", "test \"$(basename \"$PWD\")\" = shop"]], compare=["true"])
        self.assertEqual(self.repo.gate()[0], 0)
        self.assertEqual(len(self.repo.git("worktree", "list").splitlines()), 1)
        self.assertEqual([p.name for p in self.repo.path.parent.iterdir()], ["shop"])

    def test_a_default_branch_that_moves_during_the_checks_is_refused(self):
        other = self.repo.temp / "other"
        script = (f"git clone -q '{self.repo.origin}' '{other}' && cd '{other}' && echo x > x && git add x && "
                  "git -c user.name=T -c user.email=t@example.com commit -qm x && git push -q origin HEAD:main")
        self.repo.write_config(checks=[["sh", "-c", script]])
        self.refused("main moved while the checks ran")


class CopyIsolationTest(MergeGateCase):
    def assert_ends(self, pidfile):
        self.assertTrue(pidfile.exists(), "the command did not run")
        pid = int(pidfile.read_text())
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.05)
        os.kill(pid, 9)
        self.fail("the background process outlived its command")

    def test_the_copies_run_no_hook_of_the_branch(self):
        hooked, ran = self.repo.temp / "hooked", self.repo.temp / "ran"
        hook = self.repo.path / ".hooks" / "post-checkout"
        hook.parent.mkdir()
        hook.write_text(f"#!/bin/sh\ntouch '{hooked}'\n")
        hook.chmod(0o755)
        self.repo.commit({})
        self.repo.open_pr()
        self.repo.git("config", "core.hooksPath", ".hooks")
        self.repo.write_config(checks=[["touch", str(ran)]], compare=["true"])
        code, result = self.repo.gate()
        self.assertEqual(code, 0, result)
        self.assertTrue(ran.exists(), "the check did not run")
        self.assertFalse(hooked.exists())

    def test_a_sparse_worktree_still_gets_a_full_copy(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        self.repo.git("sparse-checkout", "set", "src")
        self.repo.write_config(checks=[["test", "-f", "notes/a.md"]])
        code, result = self.repo.gate()
        self.assertEqual(code, 0, result)

    def test_a_background_process_ends_with_its_command(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        pidfile = self.repo.temp / "pid"
        self.repo.write_config(checks=[["sh", "-c", f"sleep 60 & echo $! > '{pidfile}'"]])
        started = time.monotonic()
        code, result = self.repo.gate()
        self.assertEqual(code, 0, result)
        self.assert_ends(pidfile)
        self.assertLess(time.monotonic() - started, 30)

    def test_the_timeout_ends_the_whole_process_group(self):
        command_reasons = getattr(merge_gate, "command_reasons", None)
        self.assertIsNotNone(command_reasons)
        head = self.repo.commit({"src/app.py": "print(2)\n"})
        pidfile = self.repo.temp / "pid"
        command = ["sh", "-c", f"sleep 60 & echo $! > '{pidfile}'; sleep 60"]
        rule = merge_config.Rule([command], [], [], [])
        with mock.patch.object(merge_gate, "TIMEOUT_SECONDS", 3):
            reasons = command_reasons(self.borrowed(self.repo.path), rule, self.repo.base, head)
        self.assertTrue(reasons and reasons[0].startswith("check failed (124)"), reasons)
        self.assert_ends(pidfile)


class CommandResultTest(MergeGateCase):
    def open_change(self, files=None):
        self.repo.commit(files or {"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def test_a_failure_line_repeated_on_the_branch_is_new(self):
        self.open_change({"lint.txt": "old failure\nold failure\n"})
        self.repo.write_config(compare=["sh", "-c", "cat lint.txt; exit 1"])
        self.refused("new line from compare: old failure")

    def test_a_compare_that_fails_on_the_branch_only_is_refused(self):
        self.open_change()
        self.repo.write_config(compare=["sh", "-c", "echo finding; if grep -q 2 src/app.py; then exit 1; fi"])
        self.refused("compare fails on the branch only")

    def test_a_command_does_not_repair_the_failure_of_another(self):
        self.open_change({"src/broken": "1\n"})
        self.repo.write_config(checks=[["rm", "src/broken"], ["sh", "-c", "sleep 1; test ! -e src/broken"]])
        self.refused("check failed (1)")


class CommandEnvironmentTest(MergeGateCase):
    def setUp(self):
        super().setUp()
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def test_pwd_names_the_copy(self):
        (self.repo.path / "only_here").write_text("1\n")
        self.repo.env["PWD"] = str(self.repo.path)
        probe = "import os; open(os.path.join(os.environ['PWD'], 'only_here'))"
        self.repo.write_config(checks=[[sys.executable, "-c", probe]])
        self.refused("check failed (1)")

    def test_a_variable_does_not_lead_into_the_worktree(self):
        (self.repo.path / "only_here.py").write_text("")
        self.repo.env["PYTHONPATH"] = str(self.repo.path)
        self.repo.write_config(checks=[[sys.executable, "-c", "import only_here"]])
        self.refused("check failed (1)")

    def test_a_path_entry_in_the_worktree_is_left_out(self):
        tool = self.repo.path / "bin" / "only-here"
        tool.parent.mkdir()
        tool.write_text("#!/bin/sh\nexit 0\n")
        tool.chmod(0o755)
        link = self.repo.temp / "linked-bin"
        os.symlink(tool.parent, link)
        search = self.repo.env["PATH"]
        self.repo.write_config(checks=[["only-here"]])
        for entry in (tool.parent, link):
            with self.subTest(entry=entry.name):
                self.repo.env["PATH"] = f"{entry}{os.pathsep}{search}"
                self.refused("check failed (127)")

    def test_the_commands_get_none_of_the_token_variables(self):
        names = ("GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN")
        self.repo.env.update({name: "fake" for name in names})
        probe = f"import os, sys; sys.exit(any(name in os.environ for name in {names!r}))"
        self.repo.write_config(checks=[[sys.executable, "-c", probe]])
        self.assertEqual(self.repo.gate()[0], 0)


class CompleteCopyTest(MergeGateCase):
    def put_on_main(self, add):
        self.repo.git("switch", "-q", "main")
        add()
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.git("push", "-q", "origin", "main")
        self.repo.git("switch", "-q", "topic")
        self.repo.git("rebase", "-q", "main")
        return self.repo.git("rev-parse", "main")

    def add_entry(self, mode, object_id, path):
        self.repo.git("update-index", "--add", "--cacheinfo", f"{mode},{object_id},{path}")

    def assert_incomplete(self, path):
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)
        self.assertRegex(result["reasons"][0], f"^the copy of [0-9a-f]+ is not complete: {path}$")

    def test_a_submodule_leaves_the_copy_incomplete(self):
        def add():
            self.add_entry("160000", self.repo.base, "dep")
            (self.repo.path / "dep").mkdir()

        main = self.put_on_main(add)
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(base=main)
        self.assert_incomplete("dep")

    def test_two_names_that_differ_in_letter_case_need_both_files(self):
        if not (self.repo.path / "SRC").exists():
            self.skipTest("the disk tells letter case apart")
        for name, source in (("Case.txt", "src/app.py"), ("case.txt", "lint.txt")):
            self.add_entry("100644", self.repo.git("rev-parse", f"HEAD:{source}"), name)
        self.repo.git("commit", "-q", "-m", "change")
        self.repo.open_pr()
        self.assert_incomplete("[Cc]ase.txt")

    def test_a_line_ending_attribute_leaves_the_copy_incomplete(self):
        self.repo.commit({".gitattributes": "src/app.py text eol=crlf\n", "src/app.py": "print(2)\n"})
        self.repo.open_pr()
        self.assert_incomplete("src/app.py")

    def test_a_local_filter_does_not_change_the_copy(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        (self.repo.path / ".git/info").mkdir(exist_ok=True)
        (self.repo.path / ".git/info/attributes").write_text("src/app.py filter=local\n")
        self.repo.git("config", "filter.local.smudge", "sed s/print/PRINT/")
        code, result = self.repo.gate()
        self.assertEqual(code, 0, result)

    def test_unusual_entries_are_still_a_complete_copy(self):
        def add():
            for name in ("run.sh", "empty", "with space", "new\nline", "gr\u00fcn"):
                (self.repo.path / name).write_text("" if name == "empty" else "1\n")
            (self.repo.path / "run.sh").chmod(0o755)
            os.symlink("notes/a.md", self.repo.path / "file-link")
            os.symlink("notes", self.repo.path / "folder-link")
            os.symlink("missing", self.repo.path / "broken-link")
            self.repo.git("add", "-A")

        main = self.put_on_main(add)
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr(base=main)
        self.repo.write_config(compare=["true"])
        code, result = self.repo.gate()
        self.assertEqual(code, 0, result)

    def test_a_sha256_repository_gets_a_complete_copy(self):
        path = self.repo.temp / "long" / "shop"
        path.mkdir(parents=True)

        def git(*args):
            return subprocess.run(["git", "-C", str(path), "-c", "user.name=T", "-c", "user.email=t@example.com",
                                   "-c", "commit.gpgsign=false", *args], check=True, capture_output=True,
                                  text=True, env=self.repo.env).stdout.strip()

        git("init", "-q", "--object-format=sha256")
        (path / "a.txt").write_text("1\n")
        git("add", "a.txt")
        git("commit", "-q", "-m", "change")
        head = git("rev-parse", "HEAD")
        self.assertEqual(len(head), 64)
        rule = merge_config.Rule([["test", "-f", "a.txt"]], [], [], [])
        self.assertEqual(merge_gate.command_reasons(self.borrowed(path), rule, head, head), [])


class GitHookTest(MergeGateCase):
    def test_no_git_call_of_the_gate_runs_a_hook_of_the_branch(self):
        for name, key, value in (("reference-transaction", "core.hooksPath", ".hooks"),
                                 ("fsmonitor", "core.fsmonitor", ".hooks/fsmonitor")):
            with self.subTest(name):
                self.repo.git("switch", "-q", "-C", "topic", "main")
                hooked = self.repo.temp / f"ran-{name}"
                hook = self.repo.path / ".hooks" / name
                hook.parent.mkdir(exist_ok=True)
                hook.write_text(f"#!/bin/sh\ntouch '{hooked}'\n")
                hook.chmod(0o755)
                self.repo.commit({})
                self.repo.open_pr()
                self.repo.git("update-ref", "-d", "refs/remotes/origin/main")
                self.repo.git("config", key, value)
                code, result = self.repo.gate()
                self.repo.git("config", "--unset", key)
                self.assertEqual(code, 0, result)
                self.assertFalse(hooked.exists(), "the gate ran a hook of the branch")


class BranchProgramCase(MergeGateCase):
    def setUp(self):
        super().setUp()
        self.marker = self.repo.temp / "ran"

    def add_program(self, name, then="exit 0"):
        program = self.repo.path / name
        program.parent.mkdir(exist_ok=True)
        program.write_text(f"#!/bin/sh\necho {program.name} >> '{self.marker}'\n{then}\n")
        program.chmod(0o755)

    def programs_run(self):
        return sorted(set(self.marker.read_text().split())) if self.marker.exists() else []

    def assert_passes_alone(self, cwd=None):
        code, result = self.repo.gate(cwd=cwd)
        self.assertEqual(self.programs_run(), [])
        self.assertEqual(code, 0, result)

    def assert_error(self, needle, cwd=None):
        code, result = self.repo.gate(cwd=cwd)
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)
        self.assertIn(needle, result["reasons"][0])


class SearchPathTest(BranchProgramCase):
    def setUp(self):
        super().setUp()
        self.search = self.repo.env["PATH"]
        for name in ("git", "gh", "nice"):
            self.add_program(f"bin/{name}", f"exec '{shutil.which(name, path=self.search)}' \"$@\"")
        self.repo.commit({})
        self.repo.open_pr()

    def test_a_tracked_tool_does_not_stand_in_for_the_real_one(self):
        for entry in (str(self.repo.path / "bin"), "bin"):
            with self.subTest(entry=os.path.basename(entry), absolute=os.path.isabs(entry)):
                self.marker.unlink(missing_ok=True)
                self.repo.env["PATH"] = f"{entry}{os.pathsep}{self.search}"
                self.assert_passes_alone(cwd=self.repo.path)

    def test_a_search_path_inside_the_worktree_only_is_an_error(self):
        self.repo.env["PATH"] = str(self.repo.path / "bin")
        self.assert_error("PATH", cwd=self.repo.path)
        self.assertEqual(self.programs_run(), [])

    def test_an_unreadable_entry_does_not_stop_the_gate(self):
        if os.geteuid() == 0:
            self.skipTest("root reads every folder")
        locked = self.repo.temp / "locked"
        locked.mkdir(0o000)
        self.addCleanup(locked.chmod, 0o700)
        self.repo.env["PATH"] = f"{locked / 'bin'}{os.pathsep}{self.search}"
        self.assert_passes_alone()

    def test_gh_runs_outside_the_worktree(self):
        fake = self.repo.temp / "bin" / "fake_gh.py"
        folders = self.repo.temp / "folders"
        fake.write_text(f"import os\nprint(os.getcwd(), file=open({str(folders)!r}, 'a'))\n" + fake.read_text())
        self.assert_passes_alone(cwd=self.repo.path)
        for folder in folders.read_text().splitlines():
            self.assertNotIn(self.repo.path, [pathlib.Path(folder), *pathlib.Path(folder).parents])


class VariableTest(BranchProgramCase):
    def setUp(self):
        super().setUp()
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def test_a_variable_that_names_a_folder_of_the_worktree_is_an_error(self):
        folder = self.repo.path / "private"
        folder.mkdir()
        link = self.repo.temp / "link"
        os.symlink(folder, link)
        for name in ("HOME", "TMPDIR", "XDG_CONFIG_HOME", "GH_CONFIG_DIR", "SSH_AUTH_SOCK", "SSL_CERT_FILE",
                     "SSL_CERT_DIR"):
            before = self.repo.env.get(name)
            for value in (str(folder), str(link), "private"):
                with self.subTest(name=name, value=os.path.basename(value), absolute=os.path.isabs(value)):
                    self.repo.env[name] = value
                    self.assert_error(name, cwd=self.repo.path)
            self.repo.env.pop(name)
            if before is not None:
                self.repo.env[name] = before

    def test_each_folder_of_a_list_counts(self):
        self.repo.env["SSL_CERT_DIR"] = f"{self.repo.temp}{os.pathsep}{self.repo.path}"
        self.assert_error("SSL_CERT_DIR")

    def test_ruby_loads_no_library_of_the_branch(self):
        self.repo.commit({"lib/yaml.rb": f"File.write({json.dumps(str(self.marker))}, 'yaml')\n"})
        self.repo.open_pr()
        self.repo.env["RUBYLIB"] = str(self.repo.path / "lib")
        self.assert_passes_alone()

    def test_gh_gets_named_variables_only(self):
        fake = self.repo.temp / "bin" / "fake_gh.py"
        names = self.repo.temp / "names"
        fake.write_text(f"import os\nopen({str(names)!r}, 'w').write(' '.join(os.environ))\n" + fake.read_text())
        self.repo.env.update(OTHER_SETTING="x", SSH_AUTH_SOCK="/nonexistent/agent", https_proxy="http://proxy.example")
        self.assert_passes_alone()
        found = names.read_text().split()
        for name in ("GH_TOKEN", "SSH_AUTH_SOCK", "https_proxy"):
            self.assertIn(name, found)
        self.assertNotIn("OTHER_SETTING", found)

    def test_a_value_that_is_no_path_passes(self):
        self.repo.env.update(USER="src", LOGNAME="src", LANG="C", LC_ALL="", TERM="dumb", NO_PROXY="192.0.2.0/24")
        self.assert_passes_alone()


class RepositoryConfigTest(BranchProgramCase):
    def has_config_hooks(self):
        probe = self.repo.temp / "probe"
        self.repo.git("-c", "hook.probe.event=reference-transaction", "-c", f"hook.probe.command=touch '{probe}'",
                      "update-ref", "refs/heads/probe", "HEAD")
        return probe.exists()

    def test_a_hook_from_the_configuration_does_not_run(self):
        if not self.has_config_hooks():
            self.skipTest("this git reads no hook from its configuration")
        self.add_program("tools/hook")
        self.repo.commit({})
        self.repo.open_pr()
        self.repo.git("update-ref", "-d", "refs/remotes/origin/main")
        self.repo.git("config", "hook.mine.command", "tools/hook")
        for event in ("reference-transaction", "post-checkout"):
            with self.subTest(event):
                self.repo.git("config", "hook.mine.event", event)
                self.marker.unlink(missing_ok=True)
                self.assert_passes_alone()

    def test_a_filter_with_a_relative_command_does_not_run(self):
        self.add_program("filters/smudge", "exec cat")
        self.repo.commit({".gitattributes": "src/app.py filter=local\n", "src/app.py": "print(2)\n"})
        self.repo.open_pr()
        self.repo.git("config", "filter.local.smudge", "filters/smudge")
        self.assert_error("a content filter applies to src/app.py")
        self.assertEqual(self.programs_run(), [])

    def test_an_included_file_of_the_branch_does_not_redirect_origin(self):
        old = self.repo.temp / "old" / self.repo.temp.name / "shop.git"
        self.repo.git("clone", "-q", "--bare", str(self.repo.origin), str(old))
        self.repo.commit({"redirect.cfg": f'[url "{old}"]\n\tinsteadOf = {self.repo.origin}\n'})
        self.repo.open_pr()
        self.repo.advance_main({"notes/b.md": "two\n"})
        self.repo.git("config", "include.path", "../redirect.cfg")
        self.refused("not rebased on main")

    def test_the_configuration_of_the_operator_reaches_the_remote(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        home = self.repo.temp / "home"
        home.mkdir()
        alias = f"alias:{self.repo.temp.name}/"
        (home / ".gitconfig").write_text(
            f'[safe]\n\tbareRepository = explicit\n[url "{self.repo.temp}/"]\n\tinsteadOf = "{alias}"\n')
        self.repo.env["HOME"] = str(home)
        self.repo.git("remote", "set-url", "origin", f"{alias}shop.git")
        self.assert_passes_alone()

    def test_a_repeated_or_missing_url_is_an_error(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        self.repo.git("config", "--add", "remote.origin.url", str(self.repo.temp / "other.git"))
        self.assert_error("origin")
        self.repo.git("config", "--unset-all", "remote.origin.url")
        self.assert_error("origin")

    def test_a_check_does_not_change_the_repository_of_the_worktree(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        self.repo.write_config(checks=[["sh", "-c", "git config user.nickname x && git branch extra"]])
        config = self.repo.path / ".git" / "config"
        before = config.read_text(), self.repo.git("for-each-ref")
        self.assert_passes_alone()
        self.assertEqual((config.read_text(), self.repo.git("for-each-ref")), before)


class SecondFetchTest(BranchProgramCase):
    def setUp(self):
        super().setUp()
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def test_a_check_does_not_redirect_the_last_fetch(self):
        old, other = self.repo.temp / "old.git", self.repo.temp / "other"
        self.repo.git("clone", "-q", "--bare", str(self.repo.origin), str(old))
        script = (f"git config url.{old}.insteadOf {self.repo.origin} && "
                  f"git clone -q --branch main file://{self.repo.origin} {other} && cd {other} && echo x > x && "
                  "git add x && git -c user.name=T -c user.email=t@example.com commit -qm x && "
                  "git push -q origin HEAD:main")
        self.repo.write_config(checks=[["sh", "-c", script]])
        self.refused("main moved while the checks ran")

    def test_a_hook_that_a_check_writes_does_not_run(self):
        self.add_program("tools/hook")
        self.repo.commit({})
        self.repo.open_pr()
        script = ("hooks=$(git rev-parse --path-format=absolute --git-common-dir)/hooks && mkdir -p $hooks && "
                  "cp tools/hook $hooks/reference-transaction")
        self.repo.write_config(checks=[["sh", "-c", script]])
        self.assert_passes_alone()


class OperatorHookTest(BranchProgramCase):
    def test_a_global_hook_folder_in_the_worktree_does_not_run(self):
        self.add_program("tools/reference-transaction")
        self.repo.commit({})
        self.repo.open_pr()
        home = self.repo.temp / "home"
        home.mkdir()
        (home / ".gitconfig").write_text(f"[core]\n\thooksPath = {self.repo.path}/tools\n")
        self.repo.env["HOME"] = str(home)
        self.assert_passes_alone()


class FilterAttributeTest(BranchProgramCase):
    def test_a_filtered_path_is_an_error(self):
        self.repo.commit({".gitattributes": "*.bin filter=lfs\n", "model.bin": "pointer\n"})
        self.repo.open_pr()
        self.assert_error("a content filter applies to model.bin")

    def test_a_filtered_path_of_the_tip_is_an_error(self):
        main = self.repo.advance_main({".gitattributes": "*.bin filter=lfs\n", "model.bin": "pointer\n"})
        self.repo.git("rebase", "-q", "main")
        (self.repo.path / "model.bin").unlink()
        self.repo.commit({})
        self.repo.open_pr(base=main)
        self.assert_error("a content filter applies to model.bin")

    def test_only_the_attributes_of_the_commit_count(self):
        self.repo.commit({".gitattributes": "*.py -filter\n", "src/app.py": "print(2)\n"})
        self.repo.open_pr()
        home = self.repo.temp / "home"
        for folder in (self.repo.path / ".git" / "info", home / ".config" / "git"):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "attributes").write_text("*.txt filter=lfs\n")
        (self.repo.path / ".gitattributes").write_text("* filter=lfs\n")
        self.repo.env["HOME"] = str(home)
        self.repo.env.pop("XDG_CONFIG_HOME", None)
        self.assert_passes_alone()


class RepositoryLayoutTest(BranchProgramCase):
    def setUp(self):
        super().setUp()
        self.head = self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def test_the_copies_know_the_commit_and_the_tip(self):
        script = (f"test $(git rev-parse HEAD) = {self.head} && "
                  f"test $(git rev-parse refs/remotes/origin/main) = {self.repo.base}")
        self.repo.write_config(checks=[["sh", "-c", script]])
        self.assert_passes_alone()

    def test_a_relative_url_counts_from_the_top_folder(self):
        self.repo.git("remote", "set-url", "origin", f"../../../{self.repo.temp.name}/shop.git")
        self.assert_passes_alone()

    def test_a_linked_worktree_passes(self):
        linked = self.repo.temp / "linked" / "shop"
        self.repo.git("worktree", "add", "-q", "--detach", str(linked), "HEAD")
        self.repo.path = linked
        self.assert_passes_alone()

    def test_a_repository_that_borrows_its_objects_passes_until_they_are_missing(self):
        borrower = self.repo.temp / "borrower" / "shop"
        self.repo.git("clone", "-q", "--shared", str(self.repo.path), str(borrower))
        self.repo.path = borrower
        self.repo.git("remote", "set-url", "origin", str(self.repo.origin))
        self.assert_passes_alone()
        blob = self.repo.git("rev-parse", "HEAD:src/app.py")
        (self.repo.temp / "work/shop/.git/objects" / blob[:2] / blob[2:]).unlink()
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)


class MergeCommandTest(MergeGateCase):
    def setUp(self):
        super().setUp()
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.head = self.repo.open_pr()

    def test_merge_pins_the_checked_commit(self):
        code, result = self.repo.gate("merge")
        self.assertEqual((code, result.get("verdict")), (0, "merged"))
        self.assertEqual(self.repo.merge_args(), ["7", "--repo", self.repo.slug, "--squash", "--match-head-commit", self.head])

    def test_check_never_merges(self):
        self.assertEqual(self.repo.gate("check")[1].get("verdict"), "pass")
        self.assertIsNone(self.repo.merge_args())

    def test_a_refusal_never_merges(self):
        self.repo.write_config(checks=[["false"]])
        self.refused("check failed (1)", command="merge")

    def set_state(self, **flags):
        data = json.loads(self.repo.state.read_text())
        self.repo.state.write_text(json.dumps({**data, **flags}))

    def sent_error(self):
        code, result = self.repo.gate("merge")
        self.assertEqual((code, result.get("verdict"), result.get("repo"), result.get("head")),
                         (2, "error", "shop", self.head), result)
        reason = result["reasons"][0]
        self.assertTrue(reason.startswith("the merge was sent, and it may still happen: "), reason)
        return reason

    def disable_call(self):
        return ["7", "--repo", self.repo.slug, "--disable-auto"]

    def test_a_failed_merge_is_an_error(self):
        self.set_state(merge_fails=True)
        self.assertRegex(self.sent_error(), "merge refused.*OPEN after the merge")
        self.assertEqual(self.repo.disable_args(), self.disable_call())

    def test_a_lost_reply_of_a_checked_merge_is_merged(self):
        self.set_state(merge_reply_lost=True)
        code, result = self.repo.gate("merge")
        self.assertEqual((code, result.get("verdict")), (0, "merged"), result)
        self.assertIsNone(self.repo.disable_args())

    def test_a_lost_reply_of_another_merge_is_an_error(self):
        self.set_state(merge_reply_lost=True, merged_as={"headRefOid": "0" * 40})
        self.assertRegex(self.sent_error(), "reply lost.*not the checked commit")
        self.assertIsNone(self.repo.disable_args())

    def test_the_reason_keeps_every_cause_in_order(self):
        self.set_state(merge_fails=True, disable_fails=True)
        self.assertRegex(self.sent_error(), "merge refused.*OPEN after the merge.*disable refused")

    def test_a_merge_of_another_commit_or_base_is_not_merged(self):
        for changes in ({"headRefOid": "0" * 40}, {"baseRefName": "release/1"}):
            with self.subTest(changes):
                self.repo.open_pr()
                self.set_state(merged_as=changes)
                self.sent_error()
                self.assertIsNone(self.repo.disable_args())

    def test_a_queued_merge_switches_auto_merge_off(self):
        self.set_state(merge_queues=True)
        self.assertIn("OPEN after the merge", self.sent_error())
        self.assertEqual(self.repo.disable_args(), self.disable_call())
        self.assertIn("--squash", self.repo.merge_args())

    def test_a_failed_read_after_the_merge_switches_auto_merge_off(self):
        self.set_state(view_fails_after_merge=True)
        self.assertIn("view refused", self.sent_error())
        self.assertEqual(self.repo.disable_args(), self.disable_call())

    def test_a_failed_switch_off_keeps_both_causes(self):
        self.set_state(merge_queues=True, disable_fails=True)
        reason = self.sent_error()
        self.assertIn("OPEN after the merge", reason)
        self.assertIn("disable refused", reason)

    def test_merge_goes_to_the_checked_repository(self):
        self.repo.write_config(checks=[["git", "-C", str(self.repo.path), "remote", "set-url", "origin",
                                        "/srv/other/shop.git"]])
        code, result = self.repo.gate("merge")
        self.assertEqual((code, result.get("verdict")), (0, "merged"), result)
        self.assertEqual(self.repo.merge_args()[2], self.repo.slug)


class OuterRepositoryTest(MergeGateCase):
    def open_change_that_needs_the_outer_checkout(self):
        package = self.repo.path.parent / "node_modules" / "dep"
        package.parent.mkdir()
        package.write_text("1\n")
        probe = ("import pathlib, sys; "
                 "sys.exit(not any((p / 'node_modules' / 'dep').exists() for p in pathlib.Path.cwd().parents))")
        self.repo.write_config(checks=[[sys.executable, "-c", probe]])
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()

    def assert_inside_another_repository(self):
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (2, "error"), result)
        self.assertEqual(result["reasons"], [f"the worktree lies inside another repository: {self.repo.path.parent}"])

    def test_an_outer_git_folder_is_an_error(self):
        self.open_change_that_needs_the_outer_checkout()
        subprocess.run(["git", "init", "-q", str(self.repo.path.parent)], check=True, env=self.repo.env)
        self.assert_inside_another_repository()

    def test_an_outer_git_file_is_an_error(self):
        self.open_change_that_needs_the_outer_checkout()
        subprocess.run(["git", "init", "-q", f"--separate-git-dir={self.repo.temp / 'outer.git'}",
                        str(self.repo.path.parent)], check=True, env=self.repo.env)
        self.assertTrue((self.repo.path.parent / ".git").is_file())
        self.assert_inside_another_repository()

    def test_a_worktree_beside_its_main_checkout_passes(self):
        self.repo.commit({"src/app.py": "print(2)\n"})
        self.repo.open_pr()
        self.repo.git("switch", "-q", "main")
        beside = self.repo.path.parent / "shop-topic"
        self.repo.git("worktree", "add", "-q", str(beside), "topic")
        self.repo.path = beside
        code, result = self.repo.gate()
        self.assertEqual((code, result.get("verdict")), (0, "pass"), result)


if __name__ == "__main__":
    unittest.main()
