import json
import os
import pathlib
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
with open(os.environ["FAKE_GH_STATE"] + ".calls", "a") as log:
    log.write(json.dumps([sys.argv[1:], os.environ.get("GH_REPO"), os.environ.get("GH_HOST")]) + chr(10))
"""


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
        fake.write_text(GH_SPY + fake.read_text())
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
            reasons = command_reasons(str(self.repo.path), rule, self.repo.base, head)
        self.assertTrue(reasons and reasons[0].startswith("check failed (124)"), reasons)
        self.assert_ends(pidfile)


if __name__ == "__main__":
    unittest.main()
