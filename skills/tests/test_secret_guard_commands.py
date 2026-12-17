import importlib.util, json, os, pathlib, shlex, subprocess, sys, tempfile, unittest
from unittest import mock

SCRIPTS = pathlib.Path(__file__).resolve().parents[1] / "run-plan" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import secret_guard as sg
import secret_guard_commands as sc

HOOK = pathlib.Path(__file__).resolve().parents[2] / "maintainer" / "hooks" / "wrap-bash-exit-code.py"
HOME = "/home-dir"
EMPTY_SETTINGS = sg.Settings((), {})
N = (f"{HOME}/.npmrc", "*/.npmrc")
S = (f"{HOME}/.ssh/*",)
G = (f"{HOME}/.config/gh/hosts.yml",)
NONE = sc.Grant((), False)


def claude_text(command):
    return ("source /home-dir/.claude/shell-snapshots/snapshot-zsh-1-a.sh 2>/dev/null || true && "
            "export SAMPLE='a b'\nunalias rm 2>/dev/null || true\n"
            "{ \\builtin shopt -u extglob || \\builtin setopt NO_EXTENDED_GLOB; } >/dev/null 2>&1 || true && "
            "eval " + shlex.quote(command) + " < /dev/null && pwd -P >| /tmp/claude-1-cwd")


def git(root, *args):
    env = {key: value for key, value in os.environ.items() if key not in sg.REPO_GIT_VARS}
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   check=True, capture_output=True, env=env)


class ExtractTest(unittest.TestCase):
    def test_quotes_and_variables_survive(self):
        self.assertEqual(sc.extract_command(claude_text('echo "it\'s $HOME"')), 'echo "it\'s $HOME"')

    def test_nested_eval_returns_inner_text(self):
        self.assertEqual(sc.extract_command(claude_text("eval 'echo a'")), "eval 'echo a'")

    def test_text_without_trailing_redirect_is_accepted(self):
        text = claude_text("echo a").replace(" < /dev/null", "")
        self.assertEqual(sc.extract_command(text), "echo a")

    def test_wrapped_command_is_unwrapped(self):
        payload = {"permission_mode": "bypassPermissions", "tool_input": {"command": "pnpm install"}}
        done = subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True, text=True)
        wrapped = json.loads(done.stdout)["hookSpecificOutput"]["updatedInput"]["command"]
        self.assertNotEqual(wrapped, "pnpm install")
        self.assertEqual(sc.extract_command(claude_text(wrapped)), "pnpm install")
        self.assertEqual(sc.extract_command(wrapped), "pnpm install")

    def test_hook_command_is_unchanged(self):
        text = "/usr/bin/python3 '/work/hooks/x.py'"
        self.assertEqual(sc.extract_command(text), text)

    def test_unrecognised_claude_text_gives_none(self):
        self.assertIsNone(sc.extract_command("source /home-dir/s.sh && echo a"))
        self.assertIsNone(sc.extract_command(claude_text("echo a").replace("&& pwd -P", "&& pwd -L")))
        self.assertIsNone(sc.extract_command(claude_text("echo a") + " && cat x"))
        self.assertIsNone(sc.extract_command(claude_text("echo a").replace(">| /tmp/claude-1-cwd", ">| x y")))


class RepoCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.realpath(tmp.name)
        git(self.repo, "init", "-q")
        for name in (".env", ".env.stage", "app.txt"):
            with open(os.path.join(self.repo, name), "w") as fh:
                fh.write("MARKER_ENV\n")
        git(self.repo, "add", "-A", "-f")
        git(self.repo, "commit", "-q", "-m", "x")
        self.tracked = (self.repo + "/.env", self.repo + "/.env.stage")

    def grant(self, command, settings=EMPTY_SETTINGS, cwd="/work/app"):
        return sc.grant(command, cwd, HOME, settings)


class GrantTest(RepoCase):
    def test_package_managers_open_npmrc(self):
        for command in ("pnpm install", "pnpm -C /work/app add zod", "yarn install", "npm ci", "npm install",
                        "cd /work/app && pnpm install", "pnpm install 2>&1", "pnpm --dir /work/app install",
                        "npm --prefix /work/app install"):
            self.assertEqual(self.grant(command), sc.Grant(N, False), command)

    def test_network_git_opens_ssh_and_gh(self):
        for command in ("git push origin main", "git -C /work/app fetch", "git ls-remote origin",
                        "git clone git@example.invalid:x/app.git", "git push -v origin main",
                        "git push -u origin main"):
            self.assertEqual(self.grant(command), sc.Grant(S + G, False), command)

    def test_credential_helper_command(self):
        command = ("GH_TOKEN=$(gh auth token -u example) git -C /work/app -c credential.helper= "
                   "-c 'credential.helper=!gh auth git-credential' push origin main")
        self.assertEqual(self.grant(command), sc.Grant(S + G, False))

    def test_pull_adds_tracked_files(self):
        self.assertEqual(self.grant(f"git -C {self.repo} pull --rebase"), sc.Grant(S + G + self.tracked, False))

    def test_local_git_commands_open_tracked_files(self):
        commands = [f"git -C {self.repo} add -A",
                    f'git -C {self.repo} -c user.name="A B" -c user.email=a@example.invalid commit -m "fix; see .env"']
        commands += [f"git -C {self.repo} {sub}" for sub in
                     ("switch main", "checkout main", "stash", "merge main", "rebase main", "worktree add /work/w2")]
        for command in commands:
            self.assertEqual(self.grant(command), sc.Grant(self.tracked, False), command)

    def test_tracked_files_come_from_the_cd_path(self):
        self.assertEqual(self.grant(f"cd {self.repo} && git add -A"), sc.Grant(self.tracked, False))
        self.assertEqual(self.grant("git add -A", cwd=self.repo), sc.Grant(self.tracked, False))

    def test_gh_opens_hosts_file(self):
        for command in ("gh pr view 1", "gh auth status", "GH_TOKEN=$(gh auth token -u example) gh pr list",
                        "gh api repos/x/app", "gh repo view", "GH_TOKEN=$(gh auth token -u example) gh api user"):
            self.assertEqual(self.grant(command), sc.Grant(G, False), command)

    def test_delete_commands(self):
        for command in ("rm -f /work/app/.env", "git -C /work/app clean -fd", "git -C /work/app worktree remove /work/w2",
                        "cd /work/app && rm -f .env", "cd /work/app && git clean -fd",
                        "cd /work/app && git worktree remove /work/w2"):
            self.assertEqual(self.grant(command), sc.Grant((), True), command)

    def test_delete_is_refused_for_mv_and_operators(self):
        for command in ("mv /work/app/.env /work/x", "rm -f .env && ls", "cd /work/app && rm -f .env && ls",
                        "GH_TOKEN=$(gh auth token -u example) rm -f .env"):
            self.assertFalse(self.grant(command).delete, command)

    def test_settings_row_adds_to_builtin(self):
        settings = sg.Settings(((("pnpm", "test:integration"), ("*/.env.integration",)),
                                (("pnpm", "install"), ("*/extra",))), {})
        self.assertEqual(self.grant("pnpm test:integration", settings), sc.Grant(("*/.env.integration",), False))
        self.assertEqual(self.grant("cd /work/app && pnpm test:integration", settings),
                         sc.Grant(("*/.env.integration",), False))
        self.assertEqual(self.grant("pnpm install", settings), sc.Grant(N + ("*/extra",), False))
        self.assertEqual(self.grant("pnpm test:integration && ls", settings), NONE)
        self.assertEqual(self.grant("pnpm test", settings), NONE)

    def test_damaged_repository_grants_no_tracked_file(self):
        with mock.patch.object(sg, "tracked_protected", side_effect=sg.GuardError("x: git ls-files failed")):
            self.assertEqual(self.grant(f"git -C {self.repo} pull"), sc.Grant(S + G, False))
            self.assertEqual(self.grant(f"git -C {self.repo} add -A"), NONE)

    def test_not_a_repository_grants_no_tracked_file(self):
        self.assertEqual(self.grant("git -C /work/none add -A"), NONE)

    def test_tracked_grant_is_void_for_preview_options(self):
        for option in ("-p", "--patch", "--pat", "-v", "--verbose", "-ap", "-av", "-i", "--interactive", "-e"):
            self.assertEqual(self.grant(f"git -C {self.repo} commit {option}"), NONE, option)
        self.assertEqual(self.grant(f"git -C {self.repo} pull -v"), sc.Grant(S + G, False))

    def test_exec_options_void_the_whole_grant(self):
        for command in ("git push --receive-pack=x origin", "git fetch --upload-pack x origin",
                        "git clone -u x git@example.invalid:x/a.git", "git clone -c core.sshCommand=x u",
                        "git ls-remote --upload-pack=x origin", "git rebase -x x main", "git rebase --exec x main",
                        "git push --exe=x origin", "git clone --config=x u"):
            self.assertEqual(self.grant(command), NONE, command)


class RefusedTest(RepoCase):
    def test_commands_that_get_the_empty_grant(self):
        commands = [
            "cat /home-dir/.npmrc", "pnpm install && cat /home-dir/.npmrc", "pnpm add x/r#v1 && cat /home-dir/.npmrc",
            "pnpm install 2>&1 | cat", "pnpm install; ls", "pnpm install | tee log", "pnpm install > log",
            "pnpm install & ls", "pnpm install $(cat .env)", "pnpm install `cat .env`", "pnpm install\nls",
            f"git -C {self.repo} add -p", f"git -C {self.repo} commit -v", f"git -C {self.repo} stash show --patch",
            f"git -C {self.repo} -c alias.x=!cat commit", f"git -C {self.repo} diff", f"git -C {self.repo} show HEAD",
            "gh auth token", "gh auth status --show-token", "gh auth status -t", "pnpm exec cat .env",
            "GH_TOKEN=$(cat .env) gh pr list", 'pnpm install "unclosed',
            "pnpm install # x; cat .env", "FOO=1 pnpm install", "pnpm install $HOME", "pnpm install ${X}",
            "pnpm -C /work/* install", "pnpm -C /work/{a,b} install", "pnpm -x install",
            "pnpm install <<EOF", "pnpm install 2>&1 2>&1", "pnpm install \\; ls",
            "git -C /work/app -c core.sshCommand=x push", "git --git-dir=/x push", "git -C push",
            "gh alias set x '!cat'", "gh alias list", "gh extension list", "gh evil", "gh config get x",
            "gh auth login", "pnpm", "", "   ", "git",
            "cd /work/app", "cd -P /work/app && pnpm install",
            "GH_TOKEN=$(gh auth token -u --show-token) gh pr list", "GH_TOKEN=$(gh auth token -u ex) $(ls)",
            "cd /work/app && pnpm install && ls", "/usr/bin/git push", "git worktree list",
        ]
        for command in commands:
            self.assertEqual(self.grant(command), NONE, repr(command))


class TargetRootsTest(RepoCase):
    def make_repo(self, parent, name):
        path = os.path.join(parent, name)
        os.makedirs(path)
        git(path, "init", "-q")
        return os.path.realpath(path)

    def test_roots_of_cwd_and_absolute_paths_in_order(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = self.make_repo(tmp.name, "a")
        b = self.make_repo(tmp.name, "b")
        roots = sc.target_roots(f"cp {a}/.npmrc {b}/", self.repo)
        self.assertEqual(roots, [self.repo, a, b])

    def test_cd_path_and_duplicates(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = self.make_repo(tmp.name, "a")
        roots = sc.target_roots(f"cd {a} && cat {a}/x {self.repo}/y", self.repo)
        self.assertEqual(roots, [self.repo, a])

    def test_relative_cd_path_resolves_against_cwd(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = self.make_repo(tmp.name, "a")
        self.assertEqual(sc.target_roots("cd a && ls", os.path.realpath(tmp.name)), [a])

    def test_sixth_root_is_dropped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repos = [self.make_repo(tmp.name, f"r{i}") for i in range(6)]
        roots = sc.target_roots("cat " + " ".join(f"{r}/f" for r in repos), self.repo)
        self.assertEqual(roots, [self.repo] + repos[:4])

    def test_unsplittable_text_gives_the_root_of_cwd(self):
        command = "cat <<EOF\ndon't\nEOF"
        self.assertEqual(sc.target_roots(command, self.repo), [self.repo])
        self.assertEqual(self.grant(command, cwd=self.repo), NONE)


GH_COMMANDS = ("agent-task", "api", "attestation", "browse", "cache", "codespace", "discussion", "event", "gist",
               "gpg-key", "issue", "label", "licenses", "org", "pr", "preview", "project", "release", "repo",
               "ruleset", "run", "search", "secret", "skill", "ssh-key", "status", "variable", "workflow")


class FixRoundTest(RepoCase):
    def test_quoted_text_is_not_shell_syntax(self):
        self.assertEqual(self.grant('gh pr create --title x --body ""'), sc.Grant(G, False))
        self.assertEqual(self.grant(f'git -C {self.repo} commit -a -m "#12 fix"'), sc.Grant(self.tracked, False))
        self.assertEqual(self.grant(f"git -C {self.repo} commit -m '~ and ; and &&'"), sc.Grant(self.tracked, False))
        self.assertEqual(self.grant("pnpm add 'a#b' \"\""), sc.Grant(N, False))
        self.assertEqual(self.grant("pnpm install '&&' ls"), sc.Grant(N, False))

    def test_real_comments_and_operators_still_void(self):
        for command in ("pnpm install #x", "pnpm install # x; cat .env", "pnpm install ;", "pnpm install '' ; ls",
                        "pnpm install 'a' #b ; ls", "pnpm install ''|cat"):
            self.assertEqual(self.grant(command), NONE, command)
        self.assertEqual(self.grant("pnpm add a#b"), sc.Grant(N, False))

    def test_option_values_are_not_flags(self):
        for tail in ('commit -am"Fix it"', "merge -Xtheirs other", "commit -m '- fix list'", "commit -m -p",
                     "commit --message -v", "commit --author='A -p' -m x", "switch -c -b", "stash push -m -p"):
            self.assertEqual(self.grant(f"git -C {self.repo} {tail}"), sc.Grant(self.tracked, False), tail)

    def test_flags_after_values_still_void_tracked(self):
        for tail in ("commit -m x -p", "commit -mx -v", "commit -pm x", "commit -am x --verbose",
                     "commit --author x -v", "merge -Xours -p"):
            self.assertEqual(self.grant(f"git -C {self.repo} {tail}"), NONE, tail)
        self.assertEqual(self.grant(f"git -C {self.repo} add -- -p x -i"), sc.Grant(self.tracked, False))

    def test_tilde_is_expanded_with_home(self):
        self.assertEqual(self.grant("cd ~/app && pnpm install"), sc.Grant(N, False))
        self.assertEqual(self.grant("git -C ~/app push"), sc.Grant(S + G, False))
        self.assertEqual(self.grant("rm -rf ~/app/.env"), sc.Grant((), True))
        self.assertEqual(self.grant("pnpm install ~"), sc.Grant(N, False))
        for command in ("pnpm -C ~user/app install", "pnpm install ~user", "pnpm install ~+", "pnpm install =ls",
                        "pnpm install ~'x'"):
            self.assertEqual(self.grant(command), NONE, command)
        self.assertEqual(self.grant("pnpm install '~user'"), sc.Grant(N, False))

    def test_cd_then_token_prefix(self):
        self.assertEqual(self.grant("cd /w && GH_TOKEN=$(gh auth token -u x) gh pr list"), sc.Grant(G, False))
        self.assertEqual(self.grant("cd /w && GH_TOKEN=$(gh auth token -u x) rm -f .env"), NONE)

    def test_gh_builtin_commands(self):
        for name in GH_COMMANDS:
            self.assertEqual(self.grant(f"gh {name} x"), sc.Grant(G, False), name)
        for name in ("alias", "co", "completion", "config", "copilot", "extension", "auth", "version", "help"):
            self.assertEqual(self.grant(f"gh {name} x"), NONE, name)
        for command in ("gh auth login", "gh auth token", "gh auth logout", "gh auth refresh", "gh auth switch"):
            self.assertEqual(self.grant(command), NONE, command)

    def test_gh_auth_status_options(self):
        for command in ("gh auth status --active", "gh auth status --hostname example.invalid", "gh auth status -a",
                        "gh auth status --json hosts", "gh auth status -h example.invalid"):
            self.assertEqual(self.grant(command), sc.Grant(G, False), command)
        for command in ("gh auth status --show-token", "gh auth status -t", "gh auth status -at",
                        "gh auth status --show-token=true", "gh auth status --active -t", "gh auth status --show"):
            self.assertEqual(self.grant(command), NONE, command)

    def test_worktree_remove_opens_tracked_files_of_the_worktree(self):
        wt = os.path.join(os.path.realpath(tempfile.mkdtemp()), "w2")
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", os.path.dirname(wt)]))
        git(self.repo, "worktree", "add", "-q", "-b", "w2", wt)
        expected = sc.Grant((wt + "/.env", wt + "/.env.stage"), True)
        self.assertEqual(self.grant(f"git -C {self.repo} worktree remove {wt}"), expected)
        self.assertEqual(self.grant(f"git -C {self.repo} worktree remove --force {wt}"), expected)
        self.assertEqual(self.grant(f"cd {self.repo} && git worktree remove {wt}"), expected)
        self.assertEqual(self.grant(f"git -C {self.repo} worktree remove {self.repo}/app.txt"), sc.Grant((), True))
        self.assertEqual(self.grant(f"git -C {self.repo} worktree remove /work/w2"), sc.Grant((), True))

    def test_unquoted_brace_expansion_voids_the_grant(self):
        self.assertEqual(self.grant("gh auth status {-t,-a}"), NONE)
        self.assertEqual(self.grant("pnpm install {a,b}"), NONE)
        self.assertEqual(self.grant("pnpm install {1..3}"), NONE)
        self.assertEqual(self.grant("pnpm install '{a,b}' x{y}"), sc.Grant(N, False))
        self.assertEqual(self.grant(f"git -C {self.repo} stash show stash@{{0}}"), sc.Grant(self.tracked, False))

    def test_changed_eval_tail_gives_none(self):
        for path in ("/tmp/x;id", "/tmp/x&&id", "/tmp/x|id", "x", "/tmp/x\\y"):
            text = claude_text("echo a").replace(">| /tmp/claude-1-cwd", ">| " + shlex.quote(path))
            self.assertIsNone(sc.extract_command(text), path)
        self.assertIsNone(sc.extract_command(claude_text("echo a").replace("/tmp/claude-1-cwd", "/tmp/c;id")))

    def test_only_spaces_and_tabs_are_stripped(self):
        self.assertEqual(self.grant(" \tpnpm install \t"), sc.Grant(N, False))
        for command in ("pnpm install\x0b", "pnpm install\xa0", "\xa0pnpm install", "pnpm\x0binstall",
                        "pnpm install\x0c"):
            self.assertEqual(self.grant(command), NONE, repr(command))


class RootsFixTest(RepoCase):
    def make_repo(self, parent, name):
        path = os.path.join(parent, name)
        os.makedirs(path)
        git(path, "init", "-q")
        return os.path.realpath(path)

    def test_paths_that_touch_operators(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = self.make_repo(tmp.name, "a")
        for command in (f"cd {a}; git add -A", f"cd {a}&& x", f"ls {a}|cat", f"cat <{a}/.npmrc", f"ls {a}>/dev/null",
                        f"echo x;cat {a}/f", f'cat "{a}/f"'):
            self.assertEqual(sc.target_roots(command, self.repo), [self.repo, a], command)
        self.assertEqual(self.grant(f"cd {a}; pnpm install", cwd=self.repo), NONE)

    def test_comment_words_are_not_paths(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = self.make_repo(tmp.name, "a")
        self.assertEqual(sc.target_roots(f"ls # {a}/f", self.repo), [self.repo])

    def test_tilde_uses_the_process_home(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        a = self.make_repo(tmp.name, "a")
        with mock.patch.dict(os.environ, {"HOME": a}):
            self.assertEqual(sc.target_roots("cat ~/f && cd ~ ; ls ~other/x", "/nowhere"), [a])

    def test_each_directory_is_resolved_once(self):
        command = "\n".join("// comment line " + str(i) for i in range(200))
        with mock.patch.object(sg, "git_root", return_value=None) as root:
            sc.target_roots(command, "/work/app")
        self.assertLessEqual(root.call_count, 3)
        words = " ".join(f"/work/d{i}/f" for i in range(200))
        with mock.patch.object(sg, "git_root", return_value=None) as root:
            sc.target_roots("cat " + words, "/work/app")
        self.assertLessEqual(root.call_count, 30)
        with mock.patch.object(sg, "git_root", side_effect=lambda path: path) as root:
            self.assertEqual(len(sc.target_roots("cat " + words, "/work/app")), 5)
        self.assertEqual(root.call_count, 5)


class ShellAgreementTest(unittest.TestCase):
    SAMPLES = ['git commit -am"Fix it"', "git commit -m '- fix list'", 'gh pr create --body ""', "a 'b c'\"d e\"f",
               "x '' y", 'a""b', "\"a b\"'c d'", 'git -c user.name="A B" commit', "say \"it's\"", "a#b c",
               "'~' x", "k=v 'a b'=c", "a\txb", "a\xa0b", "'a;b' \"c&&d\" e", 'a "b \\" c"']

    def words(self, shell, text):
        script = "show() { for w; do printf '<%s>' \"$w\"; done; }; show " + text
        done = subprocess.run([shell, "-c", script], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, (shell, text, done.stderr))
        return done.stdout

    def test_lexer_matches_the_shells(self):
        shells = [path for path in ("/bin/bash", "/bin/zsh") if os.path.exists(path)]
        if not shells:
            self.skipTest("no bash or zsh")
        for text in self.SAMPLES:
            ours = "".join(f"<{token.text}>" for token in sc._lex(text))
            for shell in shells:
                self.assertEqual(self.words(shell, text), ours, (shell, text))


if __name__ == "__main__":
    unittest.main()
