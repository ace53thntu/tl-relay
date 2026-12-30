import json
import os
import pathlib
import subprocess
import tempfile
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "guard-commits.py"
CONFIG = """commit_guard:
  owner: acme-org
  ticket_prefix: ABC
  cherry_pick_prefix: "[CP]"
  other_subjects: [acme-ui]
  protected_branches: ["uat/*", "release/*"]
  translations: ["app/i18n/*.json", "src/lib/i18n/locales/*/*/*.json"]
  local_folders: [_knowledge]
"""
OWNER = "https://github.com/acme-org/"

ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}


def git(repo, *args, check=True):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null", *args],
                          cwd=repo, check=check, capture_output=True, text=True, env=ENV).stdout


class GuardCase(unittest.TestCase):
    remote = OWNER + "shop-service"
    config = CONFIG

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = os.path.join(os.path.realpath(folder.name), "repo")
        os.mkdir(self.repo)
        self.home = os.path.join(os.path.realpath(folder.name), "home")
        os.mkdir(self.home)
        pathlib.Path(self.home, "tl-relay.yaml").write_text(self.config, encoding="utf-8")
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "remote", "add", "origin", self.remote)
        self.write("README.md", "start\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "start")

    def write(self, name, text):
        path = pathlib.Path(self.repo, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def stage(self, name, text):
        self.write(name, text)
        git(self.repo, "add", "-A")

    def commit_file(self, name, text):
        self.stage(name, text)
        git(self.repo, "commit", "-qm", "seed")

    def run_hook(self, command, cwd=None):
        payload = {"tool_name": "Bash", "cwd": cwd or self.repo, "tool_input": {"command": command}}
        result = subprocess.run(["/usr/bin/python3", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
                                env={**ENV, "TL_RELAY_HOME": self.home})
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        if not result.stdout:
            return ""
        output = json.loads(result.stdout)["hookSpecificOutput"]
        self.assertEqual(output["permissionDecision"], "deny")
        return output["permissionDecisionReason"]


class DeniedTexts(GuardCase):
    config = CONFIG + "  denied_texts:\n    \"handbook/*\": [plans/implementation/]\n"

    def test_denies_the_text_in_a_matching_file(self):
        self.stage("handbook/deep/log.md", "a\nSee plans/implementation/2026-01-01-a.md\n")
        reason = self.run_hook('git commit -m "ABC-1: add"')
        self.assertIn("handbook/deep/log.md:2", reason)
        self.assertIn("plans/implementation/", reason)

    def test_allows_other_files_and_old_lines(self):
        self.commit_file("handbook/log.md", "plans/implementation/old.md\n")
        self.stage("handbook/log.md", "plans/implementation/old.md\nnew line\n")
        self.write("src/a.md", "plans/implementation/a.md\n")
        self.assertEqual(self.run_hook('git add -A && git commit -m "ABC-1: add"'), "")


CODE = "".join("const a%d = %d;\n" % (i, i) for i in range(40))


class Comments(GuardCase):
    def test_denies_a_block_of_three_comment_lines(self):
        self.stage("src/a.ts", CODE + "// one\n// two\n// three\n" + CODE)
        self.assertIn("src/a.ts", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_denies_a_jsdoc_block_of_three_lines(self):
        self.stage("src/a.ts", CODE + "/**\n * Adds.\n */\n" + CODE)
        self.assertIn("comment", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_denies_a_python_comment_block(self):
        self.stage("tool.py", "a = 1\n" * 60 + "# one\n# two\n# three\n")
        self.assertIn("tool.py", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_denies_three_scattered_comments_above_a_tenth(self):
        self.stage("src/a.ts", "// a\nconst a = 1;\n// b\nconst b = 1;\n// c\nconst c = 1;\n")
        self.assertIn("3 of 6", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_allows_scattered_comments_under_a_tenth(self):
        self.stage("src/a.ts", "// a\n" + CODE + "// b\n" + CODE + "// c\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_allows_one_short_comment_in_a_small_change(self):
        self.stage("src/a.ts", "// The API returns seconds.\nconst a = 1;\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_ignores_directives(self):
        self.stage("src/a.ts", "// eslint-disable-next-line no-console\n// @ts-expect-error\n// prettier-ignore\nconst a = 1;\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_ignores_comments_that_were_there_before(self):
        self.commit_file("src/a.ts", "// one\n// two\n// three\nconst a = 1;\n")
        self.stage("src/a.ts", "// one\n// two\n// three\nconst a = 2;\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_ignores_generated_code(self):
        self.stage("src/api/generated/hub/endpoints.ts", "// one\n// two\n// three\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_ignores_markdown_headings(self):
        self.stage("doc.md", "# one\n# two\n# three\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")


class MachinePaths(GuardCase):
    def test_denies_a_home_path(self):
        self.stage("README.md", 'load("/Users/someone/work/a.js")\n')
        self.assertIn("README.md:1", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_denies_a_volume_path(self):
        self.stage("run.yml", "a: 1\npath: /Volumes/Disk/work\n")
        self.assertIn("run.yml:2", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_allows_a_ci_home_a_placeholder_and_a_route(self):
        self.stage("README.md", "/Users/runner/work\n/Users/<you>/work\nGET /Users/{id}/posts\nGET /api/Users/active/list\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_allows_removal_of_a_home_path(self):
        self.commit_file("README.md", "/Users/someone/work\n")
        self.stage("README.md", "fixed\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")


class Translations(GuardCase):
    remote = OWNER + "farm-app"
    name = "app/i18n/sw.json"

    def setUp(self):
        super().setUp()
        self.commit_file(self.name, json.dumps({"tabs": {"myFarm": "Shamba langu"}, "days": ["Jumatatu"]}, indent=2))

    def test_denies_a_changed_value(self):
        self.stage(self.name, json.dumps({"tabs": {"myFarm": "Shamba"}, "days": ["Jumatatu"]}, indent=2))
        self.assertIn("tabs.myFarm", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_denies_a_changed_value_inside_a_list(self):
        self.stage(self.name, json.dumps({"tabs": {"myFarm": "Shamba langu"}, "days": ["Jtt"]}, indent=2))
        self.assertIn("days.0", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_allows_a_new_key_and_new_formatting(self):
        self.stage(self.name, json.dumps({"tabs": {"myFarm": "Shamba langu", "home": "Nyumbani"}, "days": ["Jumatatu"]}))
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_allows_a_json_file_that_is_not_a_locale(self):
        self.commit_file("app/config.json", '{"a": "1"}')
        self.stage("app/config.json", '{"a": "2"}')
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")


class FieldForceTranslations(GuardCase):
    remote = OWNER + "field-app"
    folder = "src/lib/i18n/locales/id/"

    def test_denies_a_changed_value(self):
        self.commit_file(self.folder + "id/common.json", '{"logout": "Logout"}')
        self.stage(self.folder + "id/common.json", '{"logout": "Keluar"}')
        self.assertIn("logout", self.run_hook("git commit -m 'ABC-1: x'"))

    def test_allows_a_new_lz_version(self):
        self.commit_file(self.folder + "lz-version.json", '{"version": "1"}')
        self.stage(self.folder + "lz-version.json", '{"version": "2"}')
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")


BAD = "/Volumes/Disk/work\n"


class WhatTheCommitHolds(GuardCase):
    def test_sees_a_file_that_the_same_command_adds(self):
        self.write("new.txt", BAD)
        self.assertIn("new.txt:1", self.run_hook("git add new.txt && git commit -m 'ABC-1: x'"))

    def test_sees_changes_that_commit_all_takes(self):
        self.write("README.md", BAD)
        self.assertIn("README.md:1", self.run_hook("git commit -am 'ABC-1: x'"))

    def test_sees_a_path_named_on_the_commit(self):
        self.write("README.md", BAD)
        self.assertIn("README.md:1", self.run_hook("git commit -m 'ABC-1: x' -- README.md"))

    def test_ignores_a_file_that_is_not_staged(self):
        self.write("README.md", BAD)
        self.stage_only("ok.txt", "fine\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")

    def test_ignores_staged_files_outside_the_paths_named_on_the_commit(self):
        self.stage("other.txt", BAD)
        self.write("README.md", "fine\n")
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x' README.md"), "")

    def stage_only(self, name, text):
        self.write(name, text)
        git(self.repo, "add", name)

    def test_leaves_the_real_index_alone(self):
        self.write("new.txt", BAD)
        self.run_hook("git add new.txt && git commit -m 'ABC-1: x'")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "?? new.txt\n")

    def test_sees_the_first_part_of_an_amended_commit(self):
        self.commit_file("a.txt", BAD)
        self.assertIn("a.txt:1", self.run_hook("git commit --amend --no-edit"))

    def test_finds_the_repository_through_dash_c(self):
        self.stage("a.txt", BAD)
        self.assertIn("a.txt:1", self.run_hook("git -C %s commit -m 'ABC-1: x'" % self.repo, cwd="/"))

    def test_finds_the_repository_through_cd(self):
        self.stage("a.txt", BAD)
        self.assertIn("a.txt:1", self.run_hook("cd %s && git commit -m 'ABC-1: x'" % self.repo, cwd="/"))

    def test_works_in_a_worktree(self):
        tree = self.repo + "-tree"
        git(self.repo, "worktree", "add", "-q", "-b", "side", tree)
        pathlib.Path(tree, "a.txt").write_text(BAD)
        self.assertIn("a.txt:1", self.run_hook("git add -A && git commit -m 'ABC-1: x'", cwd=tree))

    def test_skips_a_cherry_pick_in_progress(self):
        self.commit_file("a.txt", "one\n")
        git(self.repo, "checkout", "-qb", "side", "HEAD~1")
        self.commit_file("a.txt", BAD)
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "cherry-pick", "side", check=False)
        self.stage("a.txt", BAD)
        self.assertEqual(self.run_hook("git commit --no-edit"), "")

    def test_ignores_a_message_that_only_names_the_command(self):
        self.stage("a.txt", BAD)
        self.assertEqual(self.run_hook("echo 'git commit -m x'"), "")


class OtherOwner(GuardCase):
    remote = "https://github.com/someone/other"

    def test_allows_commits_and_pushes_outside_the_owner(self):
        self.stage("a.txt", BAD)
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x' && git push origin HEAD:release/v1"), "")


class Pushes(GuardCase):
    def test_denies_protected_targets(self):
        for args in ("origin release/v4.18.0", "origin HEAD:uat/v2.0.0", "origin HEAD:refs/heads/release/v1",
                     "origin +release/v1", "origin :release/v1", "origin --delete uat/v1", "--force-with-lease origin release/v1",
                     "-u origin uat/v1", "origin main release/v1"):
            with self.subTest(args):
                self.assertIn("pull request", self.run_hook("git push " + args))

    def test_denies_a_bare_push_from_a_protected_branch(self):
        git(self.repo, "checkout", "-qb", "release/v1")
        for args in ("", " origin", " origin HEAD", " -u origin HEAD"):
            with self.subTest(args):
                self.assertIn("release/v1", self.run_hook("git push" + args))

    def test_denies_a_bare_push_that_tracks_a_protected_branch(self):
        git(self.repo, "checkout", "-qb", "side")
        git(self.repo, "config", "branch.side.remote", "origin")
        git(self.repo, "config", "branch.side.merge", "refs/heads/uat/v1")
        git(self.repo, "config", "push.default", "upstream")
        self.assertIn("uat/v1", self.run_hook("git push"))

    def test_follows_a_branch_change_in_the_same_command(self):
        git(self.repo, "checkout", "-qb", "release/v1")
        self.assertEqual(self.run_hook("git checkout -b ABC-1-x-cp && git push -u origin HEAD"), "")
        git(self.repo, "checkout", "-qb", "side")
        self.assertIn("release/v1", self.run_hook("git switch release/v1 && git push"))

    def test_denies_a_push_after_a_token_prefix(self):
        self.assertIn("release/v1", self.run_hook("GH_TOKEN=$(gh auth token -u a) git push origin release/v1"))

    def test_allows_other_pushes(self):
        for args in ("origin ABC-1-release-cp", "origin release/v1:ABC-1-x-cp", "-u origin HEAD", "origin --tags",
                     "origin feature/release/v1", "--dry-run origin release/v1"):
            with self.subTest(args):
                self.assertEqual(self.run_hook("git push " + args), "")


class Subjects(GuardCase):
    def test_denies_bad_messages(self):
        for args, reason in (("-m 'fix login'", "ABC-<id>: "), ("-m '[ABC-1][GHAS] Fix glob'", "ABC-<id>: "),
                             ("-m 'ABC-1 fix(auth): x'", "ABC-<id>: "), ("-m '[CP] fix login'", "ABC-<id>: "),
                             ("-m 'ABC-1: %s'" % ("a" * 65), "72 characters"), ("-m 'ABC-1: x' -m 'more'", "one line"),
                             ("-m 'ABC-1: x\n\nmore'", "one line"), ("--message='fix login'", "ABC-<id>: "),
                             ("-am 'fix login'", "ABC-<id>: ")):
            with self.subTest(args):
                self.assertIn(reason, self.run_hook("git commit " + args))

    def test_allows_good_messages(self):
        for args in ("-m 'ABC-1: fix login'", "-m '[CP] ABC-1: fix login'", "-m 'ABC-1: %s'" % ("a" * 64),
                     "-m '[CP] ABC-1: %s'" % ("a" * 64), "-m 'ABC-1: %s (#1234)'" % ("a" * 64), "--amend --no-edit",
                     "--fixup HEAD", '-m "$MESSAGE"'):
            with self.subTest(args):
                self.assertEqual(self.run_hook("git commit " + args), "")

    def test_reads_a_message_from_a_heredoc(self):
        text = "git commit -m \"$(cat <<'EOF'\n%s\nEOF\n)\""
        self.assertIn("ABC-<id>: ", self.run_hook(text % "fix login"))
        self.assertEqual(self.run_hook(text % "ABC-1: fix login"), "")

    def test_ignores_a_heredoc_that_is_not_the_message(self):
        self.assertEqual(self.run_hook("c() { git commit -m \"$1\"; }\ncat > /dev/null <<'EOF'\nprint(1)\nEOF\nc 'ABC-1: x'"), "")

    def test_reads_a_message_from_standard_input(self):
        self.assertIn("ABC-<id>: ", self.run_hook("git commit -F - <<'EOF'\nfix login\nEOF"))

    def test_reads_a_message_from_a_file(self):
        self.write("message.txt", "fix login\n")
        self.assertIn("ABC-<id>: ", self.run_hook("git commit -F message.txt"))


class ConventionalRepository(GuardCase):
    remote = OWNER + "acme-ui.git"

    def test_allows_conventional_subjects(self):
        self.assertEqual(self.run_hook("git commit -m 'feat: add button' && gh pr create --title 'feat: add button' --body x"), "")


class EpicTitles(GuardCase):
    config = CONFIG + "  epic_titles: [shop-service]\n"

    def test_denies_a_title_without_the_epic(self):
        for title in ("ABC-1: x", "[CP] ABC-1: x", "[ABC-2][CP] ABC-1: x", "[ABC-2] [ABC-1]: x", "[ABC-2] x", "[ABC-2] ABC-1: "):
            for action in ("create", "edit 5"):
                with self.subTest(title=title, action=action):
                    self.assertIn("[ABC-<epic>] ABC-<id>: ", self.run_hook("gh pr %s --title '%s'" % (action, title)))

    def test_allows_a_title_with_the_epic(self):
        for title in ("[ABC-2] ABC-1: x", "[CP] [ABC-2] ABC-1: x", "[CP] [ABC-2] ABC-1: %s" % ("a" * 64)):
            with self.subTest(title=title):
                self.assertEqual(self.run_hook("gh pr create --title '%s' --body x" % title), "")

    def test_keeps_the_ticket_format_for_commits(self):
        self.assertEqual(self.run_hook("git commit -m 'ABC-1: x'"), "")
        self.assertIn("commit subject", self.run_hook("git commit -m '[ABC-2] ABC-1: x'"))

    def test_keeps_the_ticket_format_in_other_repositories(self):
        command = "gh pr create -R acme-org/web --title '%s' --body x"
        self.assertEqual(self.run_hook(command % "ABC-1: x", cwd="/"), "")
        self.assertIn("title", self.run_hook(command % "[ABC-2] ABC-1: x", cwd="/"))


class PullRequests(GuardCase):
    def test_denies_bad_titles(self):
        for args in ("create --title 'fix login' --body x", "create -t 'fix login' -b x", "edit 5 --title='[ABC-1][GHAS] Fix'",
                     "create --title 'ABC-1: %s' --body x" % ("a" * 65)):
            with self.subTest(args):
                self.assertIn("title", self.run_hook("GH_TOKEN=$(gh auth token -u a) gh pr " + args))

    def test_denies_a_cherry_pick_title_without_the_prefix(self):
        for args in ("--base release/v1 --head ABC-1-x-cp --body x", "-B uat/v1 -H ABC-1-x --body 'Cherry-pick of #5.'",
                     "--base release/v1 --head ABC-1-x-cp"):
            with self.subTest(args):
                self.assertIn("[CP]", self.run_hook("gh pr create --title 'ABC-1: x' " + args))

    def test_reads_the_branch_that_the_same_command_creates(self):
        command = "git checkout -b ABC-1-x-cp && gh pr create --base release/v1 --title '%s' --body x"
        self.assertIn("[CP]", self.run_hook(command % "ABC-1: x"))
        self.assertEqual(self.run_hook(command % "[CP] ABC-1: x"), "")

    def test_allows_a_release_fix_that_is_no_cherry_pick(self):
        self.assertEqual(self.run_hook("gh pr create --base release/v1 --head ABC-1-x --title 'ABC-1: x' --body x"), "")

    def test_denies_local_references_in_a_description(self):
        for text in ("All tests pass locally.", "Read /Users/someone/work/a.md", "See _knowledge/plans/a.md", "The token is in .npmrc",
                     "Not run on this machine.", "Built in a worktree.", "https://claude.ai/code/session_1", "Generated with [Claude Code]"):
            for name in ("create --title 'ABC-1: x'", "edit 5"):
                with self.subTest((text, name)):
                    self.assertIn("description", self.run_hook("gh pr %s --body '%s'" % (name, text)))

    def test_allows_a_clean_description(self):
        text = "The lockfile was regenerated with yarn. The build mounts the registry token."
        self.assertEqual(self.run_hook("gh pr create --title 'ABC-1: x' --body '%s'" % text), "")

    def test_allows_the_knowledge_folder_of_a_repository_that_tracks_it(self):
        self.write("_knowledge/log.md", "log\n")
        git(self.repo, "add", "-f", "_knowledge/log.md")
        self.assertEqual(self.run_hook("gh pr create --title 'ABC-1: x' --body 'Updates _knowledge/log.md'"), "")

    def test_reads_a_description_from_a_file(self):
        self.write("body.md", "Tests pass locally.\n")
        self.assertIn("locally", self.run_hook("gh pr create --title 'ABC-1: x' --body-file body.md"))

    def test_reads_a_description_from_a_heredoc(self):
        for command in ("gh pr create --title 'ABC-1: x' --body \"$(cat <<'EOF'\nTests pass locally.\nEOF\n)\"",
                        "gh pr edit 5 --body-file - <<'EOF'\nTests pass locally.\nEOF",
                        "cat > new.md <<'EOF'\nTests pass locally.\nEOF\ngh pr create --title 'ABC-1: x' -F new.md"):
            with self.subTest(command):
                self.assertIn("locally", self.run_hook(command))

    def test_ignores_a_heredoc_that_is_not_the_description(self):
        self.write("body.md", "Clean.\n")
        command = "cat > other.md <<'EOF'\nRuns locally.\nEOF\ngh pr create --title 'ABC-1: x' --body-file body.md"
        self.assertEqual(self.run_hook(command), "")

    def test_uses_the_repository_named_on_the_command(self):
        command = "gh pr create -R %s --title 'fix login' --body x"
        self.assertIn("title", self.run_hook(command % "acme-org/web", cwd="/"))
        self.assertEqual(self.run_hook(command % "someone/other"), "")

    def test_ignores_other_gh_commands(self):
        self.assertEqual(self.run_hook("gh pr view 5 --json title && gh pr comment 5 --body 'Passes locally'"), "")


EVERYTHING = "git commit -m 'fix login' && git push origin release/v1"


class NoConfig(GuardCase):
    config = "project:\n  name: x\n"

    def test_does_nothing(self):
        self.stage("a.txt", BAD)
        self.assertEqual(self.run_hook(EVERYTHING), "")


class OwnerOnly(GuardCase):
    config = "commit_guard:\n  owner: acme-org\n"

    def test_skips_the_checks_that_have_no_value(self):
        self.commit_file("app/i18n/sw.json", '{"a": "1"}')
        self.stage("app/i18n/sw.json", '{"a": "2"}')
        self.assertEqual(self.run_hook(EVERYTHING + " && gh pr create --title 'fix' --body 'See _knowledge/a.md'"), "")

    def test_keeps_the_checks_that_need_no_value(self):
        self.stage("a.txt", BAD)
        self.assertIn("a.txt:1", self.run_hook("git commit -m 'fix login'"))


class OtherPrefix(GuardCase):
    config = CONFIG.replace("ABC", "XY").replace("[CP]", "Backport")

    def test_reads_both_prefixes_from_the_config(self):
        self.assertEqual(self.run_hook("git commit -m 'Backport XY-1: x'"), "")
        self.assertIn("'XY-<id>: ', or 'Backport XY-<id>: '", self.run_hook("git commit -m 'ABC-1: x'"))


class BrokenConfig(GuardCase):
    config = "commit_guard:\n  owner: 5\n"

    def test_denies_a_commit_and_names_the_key(self):
        self.assertIn("commit_guard.owner", self.run_hook("git commit -m x"))

    def test_allows_other_commands(self):
        self.assertEqual(self.run_hook("git log && echo push"), "")


if __name__ == "__main__":
    unittest.main()
