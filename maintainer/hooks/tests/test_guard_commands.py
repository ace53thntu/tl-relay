import json
import os
import pathlib
import subprocess
import tempfile
import unittest

HOOK = pathlib.Path(__file__).resolve().parents[1] / "guard-commands.py"
CONFIG = """command_guard:
  limited_tests: [vitest, jest]
  repo_scripts:
    acme-app: [lint, "lint:*", format, "format:*"]
  confirm: ["acme-cli --yes"]
"""
SCRIPTS = {"test": "vitest run", "test:cov": "yarn check && jest --coverage", "check": "node ./bin/check", "slow": "yarn test",
           "test:one": "nice -n 19 vitest run --maxWorkers=1", "loop": "yarn loop", "lint": "eslint . --fix",
           "lint:fix": "eslint . --fix", "format": "prettier --write .", "format:ts": "prettier --write ."}
ENV = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
PATCH = "mcp__postman__patchCollection"
GH = """#!/bin/sh
case "$1 $2" in
  "auth token") echo "token-of-$4" ;;
  "api "*open*) [ "$GH_TOKEN" = token-of-work-user ] && echo 5 ;;
  "api "*down*) echo "no network" >&2; exit 1 ;;
esac
"""


class GuardCase(unittest.TestCase):
    config = CONFIG
    remote = "https://github.com/acme-org/acme-app.git"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = os.path.join(self.root, "repo")
        self.home = os.path.join(self.root, "home")
        os.mkdir(self.repo)
        os.mkdir(self.home)
        pathlib.Path(self.home, "tl-relay.yaml").write_text(self.config, encoding="utf-8")
        pathlib.Path(self.repo, "package.json").write_text(json.dumps({"scripts": SCRIPTS}), encoding="utf-8")
        tools = pathlib.Path(self.root, "bin")
        tools.mkdir()
        (tools / "gh").write_text(GH, encoding="utf-8")
        (tools / "gh").chmod(0o755)
        self.env = {**ENV, "TL_RELAY_HOME": self.home, "PATH": "%s:%s" % (tools, ENV["PATH"])}
        for args in (["init", "-q"], ["remote", "add", "origin", self.remote]):
            subprocess.run(["git", *args], cwd=self.repo, check=True, env=ENV)

    def hook(self, tool_input, tool="Bash", cwd=None, **extra):
        payload = {"tool_name": tool, "cwd": cwd or self.repo, "tool_input": tool_input, **extra}
        result = subprocess.run(["/usr/bin/python3", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True,
                                env=self.env)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        if not result.stdout:
            return "allow", ""
        output = json.loads(result.stdout)["hookSpecificOutput"]
        return output["permissionDecision"], output["permissionDecisionReason"]

    def check(self, decision, *commands, **extra):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.hook({"command": command}, **extra)[0], decision)


class TestRuns(GuardCase):
    def test_denies_a_run_without_nice(self):
        self.check("deny", "npx vitest run a.test.ts --maxWorkers=1", "nice npx jest --runInBand", "nice -n 5 jest -i",
                   "node node_modules/jest/bin/jest.js -w 1", "cd src && ../node_modules/.bin/vitest run --maxWorkers=1")

    def test_denies_a_run_without_a_worker_limit(self):
        self.check("deny", "nice -n 19 npx vitest run a.test.ts", "nice -n 19 jest --maxWorkers=50%",
                   "nice -n 19 pnpm -C . exec vitest run --maxWorkers 4", "nice -n 19 vitest -w 1")

    def test_names_what_is_missing(self):
        reason = self.hook({"command": "npx vitest run"})[1]
        self.assertIn("nice -n 19", reason)
        self.assertIn("--maxWorkers=1", reason)
        self.assertNotIn("without `nice", self.hook({"command": "nice -n 19 npx vitest run"})[1])

    def test_allows_a_run_with_both(self):
        self.check("allow", "nice -n 19 npx vitest run a.test.ts --maxWorkers=1", "CI=1 nice -n19 npx -y jest --runInBand a",
                   "nice -19 yarn jest -i", "timeout 60 nice -n 19 env A=1 pnpm exec vitest run --maxWorkers 1 2>&1 | tail",
                   "nice -n 19 node --no-warnings node_modules/vitest/vitest.mjs run --no-file-parallelism",
                   "nice -n 19 corepack pnpm@9.0.0 --dir . jest -w 1", "W=1; nice -n 19 jest --maxWorkers=$W")

    def test_reads_the_script_of_package_json(self):
        self.check("deny", "yarn test", "npm run test:cov -- --maxWorkers=1", "nice -n 19 npm test", "pnpm slow",
                   "nice -n 19 yarn test:cov a.test.ts")
        self.check("allow", "nice -n 19 yarn test --maxWorkers=1", "nice -n 19 npm test -- --maxWorkers=1", "yarn test:one",
                   "nice -n 19 pnpm run slow --maxWorkers=1", "yarn check", "yarn loop", "yarn install", "npm run missing")

    def test_reads_the_script_in_the_folder_of_the_option(self):
        self.check("deny", *("%s %s test" % (tool, self.repo) for tool in ("npm --prefix", "pnpm -C", "pnpm --dir", "yarn --cwd")),
                   "cd %s && npm test" % self.repo, cwd=self.root)

    def test_reads_a_command_inside_a_loop_and_a_substitution(self):
        self.check("deny", "for f in a b; do npx jest $f; done", "out=$(npx vitest run)", "if true; then jest; fi")

    def test_allows_a_command_that_runs_no_test(self):
        self.check("allow", "npx vitest --version", "jest --listTests", "vitest list", "grep -rn jest .", "echo 'npx vitest run'",
                   "cat jest.config.js", "npm view vitest version", "git commit -m 'run jest'", "cat <<E\nnpx vitest run\nE",
                   "yarn add -D jest", "npm install vitest")

    def test_checks_a_monitor(self):
        self.check("deny", "npx vitest run", tool="Monitor")


class MoreWorkers(GuardCase):
    config = CONFIG.replace("  repo_scripts:", "  max_workers: 4\n  repo_scripts:")

    def test_allows_up_to_the_limit(self):
        self.check("allow", *("nice -n 19 %s" % run for run in (
            "npx vitest run --maxWorkers=4", "jest --maxWorkers 2", "jest -w 3", "jest -i", "vitest run --no-file-parallelism",
            "npx vitest run --maxWorkers=9 --maxWorkers=4")))

    def test_denies_more_than_the_limit(self):
        self.check("deny", *("nice -n 19 %s" % run for run in (
            "npx vitest run --maxWorkers=5", "jest --maxWorkers=40", "jest -w 0", "jest --maxWorkers=50%", "vitest run",
            "npx vitest run --maxWorkers=4 --maxWorkers=9")))

    def test_names_the_limit(self):
        self.assertIn("--maxWorkers=4", self.hook({"command": "nice -n 19 jest"})[1])


class RepoScripts(GuardCase):
    def test_denies_a_listed_script(self):
        self.check("deny", "yarn lint", "yarn run format:ts", "nice -n 19 npm run lint:fix", "yarn lint app/a.ts",
                   "yarn install && yarn format")

    def test_allows_a_run_on_named_files(self):
        self.check("allow", "yarn eslint app/a.ts", "npx prettier --write app/a.ts", "yarn lint-staged", "yarn check")

    def test_finds_the_repository_from_a_subfolder(self):
        os.mkdir(os.path.join(self.repo, "app"))
        self.check("deny", "yarn lint", cwd=os.path.join(self.repo, "app"))
        self.check("deny", "yarn --cwd repo lint", cwd=self.root)


class OtherRepo(GuardCase):
    remote = "git@host:acme-org/acme-web.git"

    def test_allows_the_script(self):
        self.check("allow", "yarn lint", "yarn format:fix")


class Confirm(GuardCase):
    WRITES = ("acme-cli conf push a.md --yes", "node scripts/acme-cli/bin/cli.mjs jira comment K --yes",
              "for f in a b; do nice -n 19 acme-cli push $f --yes; done")

    def test_asks_in_the_main_session(self):
        self.check("ask", *self.WRITES)

    def test_denies_in_a_subagent(self):
        self.check("deny", *self.WRITES, agent_id="a1")
        self.assertIn("main session", self.hook({"command": self.WRITES[0]}, agent_id="a1")[1])

    def test_allows_a_dry_run_and_other_programs(self):
        self.check("allow", "acme-cli conf push a.md", "npx --yes cowsay", "echo 'acme-cli push --yes'", "grep -- --yes acme-cli")

    def test_a_denial_wins_over_a_question(self):
        self.check("deny", "acme-cli push --yes && yarn lint")


class Postman(GuardCase):
    VARIABLES = {"collectionId": "1", "collection": {"variable": [{"key": "a", "value": "1"}]}}

    def test_asks_for_a_variable_list(self):
        self.assertEqual(self.hook(self.VARIABLES, PATCH)[0], "ask")
        self.assertEqual(self.hook({"collection": json.dumps(self.VARIABLES["collection"])}, PATCH)[0], "ask")

    def test_denies_a_variable_list_in_a_subagent(self):
        self.assertEqual(self.hook(self.VARIABLES, PATCH, agent_id="a1")[0], "deny")

    def test_allows_other_fields(self):
        self.assertEqual(self.hook({"collection": {"info": {"name": "variable"}}}, PATCH)[0], "allow")
        self.assertEqual(self.hook(self.VARIABLES, "mcp__postman__putCollection")[0], "allow")


class Accounts(GuardCase):
    config = CONFIG + "  accounts:\n    acme-org: work-user\n    me: home-user\n"
    WORK, HOME = ("GH_TOKEN=$(gh auth token -u %s) " % user for user in ("work-user", "home-user"))

    def test_denies_gh_without_a_token(self):
        self.check("deny", "gh pr view 5", "nice gh pr list | head", "gh search prs --author me", "gh api graphql -f query=x",
                   "for n in 1 2; do gh pr view $n; done", "S=$(gh pr view 5 --json state)", "GH_TOKEN= gh pr view 5",
                   "GH_TOKEN=x; gh pr view 5")

    def test_names_the_account_of_the_repository(self):
        for command, user in (("gh pr view 5", "work-user"), ("gh pr view 5 -R me/tool", "home-user"),
                              ("gh api repos/me/tool/pulls", "home-user"), ("gh repo clone me/tool", "home-user"),
                              ("R=me/tool; gh pr view 5 --repo=$R", "home-user"),
                              ("gh pr view https://github.com/me/tool/pull/5", "home-user")):
            with self.subTest(command=command):
                self.assertIn("GH_TOKEN=$(gh auth token -u %s)" % user, self.hook({"command": command})[1])

    def test_denies_the_token_of_another_account(self):
        self.check("deny", self.HOME + "gh pr view 5", self.WORK + "gh pr view 5 -R me/tool", "GH_TOKEN=$(gh auth token) gh pr view 5",
                   "T=$(gh auth token --user home-user); GH_TOKEN=$T gh pr view 5",
                   "export GH_TOKEN=$(gh auth token -u home-user); gh pr view 5")

    def test_allows_the_right_token(self):
        self.check("allow", self.WORK + "gh pr view 5", self.HOME + "gh pr view 5 -R me/tool", self.WORK + "nice gh pr view 5",
                   "T=$(gh auth token -u work-user 2>/dev/null)\nGH_TOKEN=$T gh pr view 5", "env GH_TOKEN=abc gh pr view 5",
                   "export GH_TOKEN=$(gh auth token -u work-user); gh pr view 5 && gh pr list",
                   self.HOME + "gh search prs --author me", "GH_TOKEN=$TOKEN gh pr view 5")

    def test_allows_gh_that_needs_no_account(self):
        self.check("allow", "gh auth token -u work-user", "gh auth status", "gh --version", "gh pr view --help", "echo 'gh pr view'",
                   "gh api repos/other/tool/releases", "gh pr view 5 -R other/tool", "git log --grep gh")

    def test_reads_the_repository_of_the_folder(self):
        self.check("deny", "cd repo && " + self.HOME + "gh pr view 5", cwd=self.root)


class Worktrees(GuardCase):
    config = CONFIG + "  worktree_root: /srv/trees\n"

    def test_denies_a_worktree_outside_the_root(self):
        self.check("deny", "git worktree add .worktrees/a", "git worktree add -b x ../a origin/main", "git worktree add /srv/trees-old/a",
                   "git -C /srv/trees/a worktree add b/../../../c", "W=/tmp/a; git worktree add --detach $W main",
                   "git worktree add -q --reason r /srv/trees", "cd /srv && git worktree add a")

    def test_names_the_root(self):
        self.assertIn("/srv/trees/", self.hook({"command": "git worktree add a"})[1])

    def test_allows_a_worktree_below_the_root(self):
        self.check("allow", "git worktree add /srv/trees/a", "git worktree add -q -b x /srv/trees/shop/a origin/main",
                   "W=/srv/trees; git worktree add --detach \"$W/a\" main", "cd /srv/trees && git worktree add a",
                   "git -C /srv/trees worktree add ./a")

    def test_allows_an_unknown_target_and_other_actions(self):
        self.check("allow", "git worktree add $TARGET_NOBODY_SETS/a", "git worktree list", "git worktree remove a", "echo git worktree add a")


class ForcedWorktreeRemoval(GuardCase):
    def test_denies_a_forced_removal(self):
        self.check("deny", "git worktree remove --force a", "git -C . worktree remove a -f && git branch -D a",
                   "for w in a b; do git worktree remove --force $w; done")
        self.assertIn("--force", self.hook({"command": "git worktree remove -f a"})[1])

    def test_allows_a_plain_removal_and_other_forced_actions(self):
        self.check("allow", "git worktree remove a", "git worktree add --force a", "git worktree prune",
                   "echo git worktree remove --force a")


class KeptWorktrees(GuardCase):
    config = CONFIG + "  keep_worktrees: [acme-app]\n"

    def test_denies_a_removal_in_a_listed_repository(self):
        self.assertIn("acme-app stay", self.hook({"command": "git worktree remove ../a"})[1])
        self.assertIn("acme-app stay", self.hook({"command": "git -C repo worktree remove /srv/a"}, cwd=self.root)[1])

    def test_allows_other_actions(self):
        self.check("allow", "git worktree add a", "git worktree list")


class OtherKeptWorktrees(GuardCase):
    config = CONFIG + "  keep_worktrees: [acme-web]\n"

    def test_allows_a_removal(self):
        self.check("allow", "git worktree remove ../a")


class DockerVolumes(GuardCase):
    DELETES = ("docker volume rm a", "docker volume prune -f", "docker --context x volume remove a",
               "docker system prune -af --volumes", "docker compose -p x -f a.yml down -v",
               "cd . && nice docker-compose down --volumes --remove-orphans")

    def test_asks_in_the_main_session(self):
        self.check("ask", *self.DELETES)

    def test_denies_in_a_subagent(self):
        self.check("deny", *self.DELETES, agent_id="a1")

    def test_allows_commands_that_keep_volumes(self):
        self.check("allow", "docker volume ls", "docker compose down", "docker system prune -f", "docker rm -f -v a",
                   "docker run -v a:/b c", "docker compose -f down up -v", "docker volume rm --help", "echo docker volume rm a")


class BranchDeletion(GuardCase):
    config = CONFIG + "  accounts:\n    acme-org: work-user\n"
    API = "GH_TOKEN=$(gh auth token -u work-user) gh api %s repos/acme-org/acme-app/git/refs/heads/%s"

    def test_denies_the_branch_of_an_open_pull_request(self):
        self.check("deny", "git push origin --delete open-a", "git push -q -d origin open-a",
                   "git push origin :refs/heads/open-a", self.API % ("-X DELETE", "open-a"), self.API % ("--method=DELETE", "open-a"))
        self.check("deny", "B=open-a; git -C repo push origin --delete done $B", "cd repo && git push origin --delete open-a",
                   cwd=self.root)
        self.assertIn("#5", self.hook({"command": "git push origin --delete open-a"})[1])

    def test_allows_other_branches_and_pushes(self):
        self.check("allow", "git push origin --delete done", "git push origin open-a", "git push -u origin HEAD:open-a", "git push",
                   "git push origin --delete $NOBODY_SETS", self.API % ("", "open-a"), self.API % ("-X DELETE", "done"))

    def test_allows_a_command_that_tests_for_the_merge(self):
        self.check("allow", '[ "$S" = MERGED ] && git push origin --delete open-a',
                   'case "$S" in MERGED*) git push origin --delete open-a;; esac',
                   "echo $S | grep -q MERGED && git push origin --delete open-a")
        self.check("deny", "echo MERGED; git push origin --delete open-a",
                   self.API.split(" gh ")[0] + " gh pr merge 5 --squash; git push origin --delete open-a")

    def test_asks_when_github_does_not_answer(self):
        self.check("ask", "git push origin --delete down-a")
        self.check("deny", "git push origin --delete down-a", agent_id="a1")

    def test_allows_an_owner_without_an_account(self):
        subprocess.run(["git", "remote", "set-url", "origin", "git@github.com:other/tool.git"], cwd=self.repo, check=True, env=ENV)
        self.check("allow", "git push origin --delete open-a")


class LintBefore(GuardCase):
    def setUp(self):
        super().setUp()
        script = os.path.join(self.root, "lint.py")
        pathlib.Path(script).write_text("import pathlib, sys\nbad = [n for n in sys.argv[1:] if 'bad' in pathlib.Path(n).read_text()]\n"
                                        "print(*('%s:1: rule: bad' % n for n in bad), sep='\\n', end='')\nsys.exit(bool(bad))\n")
        pathlib.Path(self.home, "tl-relay.yaml").write_text(CONFIG + "  lint_before:\n    acme-cli conf push: %s\n" % script)
        for name in ("good", "bad"):
            pathlib.Path(self.repo, name + ".md").write_text(name)

    def test_denies_a_page_with_a_finding(self):
        self.check("deny", "acme-cli conf push bad.md", "acme-cli conf push bad.md --parent 5 --yes", "P=bad; acme-cli conf push $P.md",
                   "cd . && node tools/acme-cli/bin/cli.mjs conf push --quiet good.md bad.md", cwd=self.repo)
        self.assertIn("bad.md:1: rule: bad", self.hook({"command": "acme-cli conf push bad.md"})[1])

    def test_allows_a_clean_page_and_other_actions(self):
        self.check("allow", "acme-cli conf push good.md", "acme-cli conf pull bad.md", "cat bad.md", "acme-cli conf push missing.md")

    def test_a_clean_push_still_asks(self):
        self.assertEqual(self.hook({"command": "acme-cli conf push good.md --yes"})[0], "ask")

    def test_the_question_says_when_the_lint_did_not_run(self):
        decision, reason = self.hook({"command": "for f in good bad; do acme-cli conf push $f.md --yes; done"})
        self.assertEqual(decision, "ask")
        self.assertIn("lint did not run", reason)
        self.assertNotIn("lint did not run", self.hook({"command": "acme-cli conf push good.md --yes"})[1])

    def test_denies_when_the_lint_breaks(self):
        pathlib.Path(self.root, "lint.py").write_text("raise SystemExit('boom')\nx =")
        self.assertIn("could not run", self.hook({"command": "acme-cli conf push good.md"})[1])


class PageSwitches(GuardCase):
    config = CONFIG + "  page_switches: true\n"
    FILES, VERSION = ("mcp__claude-artifacts__publish_%s" % name for name in ("files", "version"))
    THEME = "<button>T</button><script>document.documentElement.setAttribute('data-theme', x)</script>"
    LANGUAGE = "<button>VI</button><script>document.documentElement.dataset.docLang = x</script>"

    def publish(self, text, name="index.html", extra=()):
        path = pathlib.Path(self.repo, "page.html")
        path.write_text(text, encoding="utf-8")
        return self.hook({"files": [{"as": name, "path": str(path)}, *extra]}, self.FILES)

    def test_denies_a_page_without_a_switch(self):
        for text, missing in ((self.THEME, "language"), (self.LANGUAGE, "theme"), ("<style>:root[data-theme=dark]{}</style>", "theme")):
            with self.subTest(text=text):
                decision, reason = self.publish(text)
                self.assertEqual(decision, "deny")
                self.assertIn("no %s switch" % missing, reason)
                self.assertEqual(self.hook({"content": text}, self.VERSION)[0], "deny")

    def test_allows_a_page_with_both(self):
        self.assertEqual(self.publish(self.THEME + self.LANGUAGE)[0], "allow")
        self.assertEqual(self.hook({"content": self.LANGUAGE.replace("dataset.docLang =", "lang =") + self.THEME}, self.VERSION)[0], "allow")

    def test_reads_the_scripts_of_the_page(self):
        script = pathlib.Path(self.repo, "app.js")
        script.write_text(self.LANGUAGE, encoding="utf-8")
        self.assertEqual(self.publish(self.THEME, extra=[{"as": "js/app.js", "path": str(script)}])[0], "allow")

    def test_allows_a_publish_without_the_page(self):
        self.assertEqual(self.publish("x", name="data.json")[0], "allow")
        self.assertEqual(self.hook({"files": [{"as": "index.html", "path": "/nonexistent/a.html"}]}, self.FILES)[0], "allow")
        self.assertEqual(self.hook({"files": []}, self.FILES)[0], "allow")


class NoPageSwitches(GuardCase):
    def test_does_not_check_a_page(self):
        self.assertEqual(self.hook({"content": "x"}, PageSwitches.VERSION)[0], "allow")


class NoConfig(GuardCase):
    config = "project:\n  name: x\n"

    def test_does_nothing(self):
        self.check("allow", "npx vitest run", "yarn lint", "acme-cli push --yes", "gh pr view 5", "git worktree add a")
        self.assertEqual(self.hook(Postman.VARIABLES, PATCH)[0], "allow")


class BrokenConfig(GuardCase):
    config = "command_guard:\n  limited_tests: 5\n"

    def test_denies_a_package_command_and_names_the_key(self):
        decision, reason = self.hook({"command": "yarn install"})
        self.assertEqual(decision, "deny")
        self.assertIn("command_guard.limited_tests", reason)

    def test_allows_other_commands(self):
        self.check("allow", "git status")


if __name__ == "__main__":
    unittest.main()
