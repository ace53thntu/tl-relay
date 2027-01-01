import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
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

    def with_child(self, session, seconds):
        child = f"import time; time.sleep({seconds})"
        text = red_fixture.FAKE_VITEST + f"\nimport subprocess\nchild = subprocess.Popen([sys.executable, '-c', {child!r}], start_new_session={session})\n"
        self.repo.runner.write_text(text + f"pathlib.Path({str(self.repo.temp / 'pid')!r}).write_text(str(child.pid))\n")
        self.repo.commit({"src/total.ts": "2", TEST: "adds | src/total.ts | 2"})

    def test_a_child_that_holds_the_output_does_not_delay_the_result(self):
        self.with_child(True, 6)
        start = time.monotonic()
        self.assertEqual([c.outcome for c in self.run_tests("HEAD", [TEST]).cases], ["passed"])
        self.assertLess(time.monotonic() - start, 5)

    def test_no_child_of_the_runner_outlives_the_run(self):
        self.with_child(False, 30)
        self.run_tests("HEAD", [TEST])
        pid = int((self.repo.temp / "pid").read_text())
        for _ in range(50):
            alive = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
            if not alive or alive.startswith("Z"):
                break
            time.sleep(0.1)
        else:
            self.fail("the child still runs")

    def outcomes(self, commit):
        try:
            return [case.outcome for case in self.run_tests(commit, [TEST]).cases]
        except red_run.RunError as error:
            return [str(error)]

    def test_a_workspace_package_runs_the_code_of_the_commit(self):
        for folder in ("", "apps/web/"):
            for name in ("pkg", "@shop/pkg"):
                with self.subTest(folder=folder, name=name):
                    self.setUp()
                    row = f"adds | {folder}node_modules/{name}/a.ts | 1"
                    old = self.repo.commit({".gitignore": "node_modules", folder + "package.json": "{}", "packages/pkg/a.ts": "1", TEST: row})
                    self.repo.commit({"packages/pkg/a.ts": "2"})
                    link = self.repo.path / folder / "node_modules" / name
                    link.parent.mkdir(parents=True)
                    link.symlink_to(self.repo.path / "packages/pkg")
                    self.assertEqual(self.outcomes(old), ["passed"])
                    self.assertEqual(self.outcomes("HEAD"), ["assertion"])
                    self.assertEqual(os.readlink(link), str(self.repo.path / "packages/pkg"))

    def test_a_workspace_package_of_a_shared_node_modules_runs_the_code_of_the_commit(self):
        self.repo.commit({".gitignore": "node_modules", "packages/pkg/a.ts": "2", TEST: "adds | node_modules/pkg/a.ts | 2"})
        main = self.repo.temp / "main"
        (main / "packages/pkg").mkdir(parents=True)
        (main / "packages/pkg/a.ts").write_text("1")
        (main / "node_modules").mkdir()
        (main / "node_modules/pkg").symlink_to(main / "packages/pkg")
        (self.repo.path / "node_modules").symlink_to(main / "node_modules")
        self.assertEqual(self.outcomes("HEAD"), ["passed"])
        self.repo.commit({"packages/pkg/a.ts": None})
        self.assertEqual(self.run_tests("HEAD", [TEST]).load_failures, {TEST: "Cannot find module 'node_modules/pkg/a.ts'"})

    def test_a_shared_node_modules_with_a_link_into_the_worktree_runs_the_code_of_the_commit(self):
        old = self.repo.commit({".gitignore": "node_modules", "packages/pkg/a.ts": "1", TEST: "adds | node_modules/pkg/a.ts | 1"})
        self.repo.commit({"packages/pkg/a.ts": "2"})
        shared = self.repo.temp / "main/node_modules"
        shared.mkdir(parents=True)
        (shared / "pkg").symlink_to(self.repo.path / "packages/pkg")
        (self.repo.path / "node_modules").symlink_to(shared)
        self.assertEqual(self.outcomes(old), ["passed"])

    def test_a_nested_link_through_a_shared_node_modules_runs_the_code_of_the_commit(self):
        self.repo.commit({".gitignore": "node_modules", "apps/web/package.json": "{}", "packages/pkg/a.ts": "2",
                          TEST: "adds | apps/web/node_modules/pkg/a.ts | 2"})
        main = self.repo.temp / "main"
        (main / "packages/pkg").mkdir(parents=True)
        (main / "packages/pkg/a.ts").write_text("1")
        (main / "node_modules").mkdir()
        (main / "node_modules/pkg").symlink_to(main / "packages/pkg")
        (self.repo.path / "node_modules").symlink_to(main / "node_modules")
        (self.repo.path / "apps/web/node_modules").mkdir()
        (self.repo.path / "apps/web/node_modules/pkg").symlink_to("../../../node_modules/pkg")
        self.assertEqual(self.outcomes("HEAD"), ["passed"])

    def test_a_node_modules_that_links_to_a_folder_with_another_name_keeps_its_packages(self):
        rows = [f"{name} | {name}/a.ts | 2" for name in ("node_modules/lib", "node_modules/@shop/lib", "apps/web/node_modules/lib")]
        self.repo.commit({".gitignore": "node_modules", "apps/web/package.json": "{}", TEST: "\n".join(rows)})
        store = self.repo.temp / "modules-cache"
        (store / ".store/lib").mkdir(parents=True)
        (store / ".store/lib/a.ts").write_text("2")
        (store / "@shop").mkdir()
        for link in (store / "lib", store / "@shop/lib"):
            link.symlink_to(store / ".store/lib")
        (self.repo.path / "node_modules").symlink_to(store)
        (self.repo.path / "apps/web/node_modules").mkdir()
        (self.repo.path / "apps/web/node_modules/lib").symlink_to("../../../node_modules/lib")
        self.assertEqual(self.outcomes("HEAD"), ["passed"] * 3)

    def test_a_link_into_a_sibling_worktree_runs_the_code_of_the_commit(self):
        self.repo.commit({".gitignore": "node_modules", "packages/pkg/a.ts": "1", TEST: "adds | node_modules/pkg/a.ts | 1"})
        sibling = self.repo.temp / "sibling"
        self.repo.git("worktree", "add", "-q", "--detach", str(sibling))
        (sibling / "packages/pkg/a.ts").write_text("2")
        shared = self.repo.temp / "main/node_modules"
        shared.mkdir(parents=True)
        (shared / "pkg").symlink_to(sibling / "packages/pkg")
        (self.repo.path / "node_modules").symlink_to(shared)
        self.assertEqual(self.outcomes("HEAD"), ["passed"])

    def test_a_linked_scope_folder_runs_the_code_of_the_commit(self):
        old = self.repo.commit({".gitignore": "node_modules", "apps/web/package.json": "{}", "packages/pkg/a.ts": "1",
                                TEST: "adds | apps/web/node_modules/@shop/pkg/a.ts | 1"})
        self.repo.commit({"packages/pkg/a.ts": "2"})
        (self.repo.path / "node_modules/@shop").mkdir(parents=True)
        (self.repo.path / "node_modules/@shop/pkg").symlink_to(self.repo.path / "packages/pkg")
        (self.repo.path / "apps/web/node_modules").mkdir()
        (self.repo.path / "apps/web/node_modules/@shop").symlink_to("../../../node_modules/@shop")
        self.assertEqual(self.outcomes(old), ["passed"])

    def test_a_workspace_executable_runs_the_code_of_the_commit(self):
        for folder in ("", "apps/web/"):
            with self.subTest(folder):
                self.setUp()
                row = f"adds | {folder}node_modules/.bin/pkg | 1"
                old = self.repo.commit({".gitignore": "node_modules", folder + "package.json": "{}", "packages/pkg/cli.ts": "1", TEST: row})
                self.repo.commit({"packages/pkg/cli.ts": "2"})
                modules = self.repo.path / folder / "node_modules"
                (modules / ".bin").mkdir(parents=True)
                (modules / "pkg").symlink_to(self.repo.path / "packages/pkg")
                (modules / ".bin/pkg").symlink_to("../pkg/cli.ts")
                self.assertEqual(self.outcomes(old), ["passed"])

    def test_a_workspace_executable_in_a_shell_file_runs_the_code_of_the_commit(self):
        old = self.repo.commit({".gitignore": "node_modules", "packages/pkg/cli.sh": "echo 1", TEST: "adds | out.txt | 1"})
        self.repo.commit({"packages/pkg/cli.sh": "echo 2"})
        modules = self.repo.path / "node_modules"
        (modules / ".bin").mkdir(parents=True)
        (modules / "pkg").symlink_to(self.repo.path / "packages/pkg")
        shim = modules / ".bin/pkg"
        shim.write_text('file="$0"\n[ -L "$file" ] && file="$(readlink "$file")"\nsh "$(dirname "$file")/../pkg/cli.sh"\n')
        text = self.repo.runner.read_text()
        self.repo.runner.write_text("import subprocess\nopen('out.txt', 'wb').write(subprocess.check_output(['sh', 'node_modules/.bin/pkg']).strip())\n" + text)
        self.assertEqual(self.outcomes(old), ["passed"])

    def test_a_worktree_with_a_separate_git_directory_runs_the_code_of_the_commit(self):
        old = self.repo.commit({".gitignore": "node_modules", "packages/pkg/a.ts": "1", TEST: "adds | node_modules/pkg/a.ts | 1"})
        self.repo.commit({"packages/pkg/a.ts": "2"})
        self.repo.git("init", "-q", "--separate-git-dir", str(self.repo.temp / "separate"))
        shared = self.repo.temp / "main/node_modules"
        shared.mkdir(parents=True)
        (shared / "pkg").symlink_to(self.repo.path / "packages/pkg")
        (self.repo.path / "node_modules").symlink_to(shared)
        self.assertEqual(self.outcomes(old), ["passed"])

    def test_a_package_outside_the_repository_keeps_its_folder(self):
        rows = [f"{folder} | {folder}node_modules/lib/a.ts | 2" for folder in ("", "apps/web/")]
        self.repo.commit({".gitignore": "node_modules", "apps/web/package.json": "{}", TEST: "\n".join(rows)})
        outside = self.repo.temp / "outside/lib"
        outside.mkdir(parents=True)
        (outside / "a.ts").write_text("2")
        (self.repo.path / "node_modules").mkdir()
        (self.repo.path / "node_modules/lib").symlink_to(outside)
        (self.repo.path / "apps/web/node_modules").symlink_to("../../node_modules")
        self.assertEqual(self.outcomes("HEAD"), ["passed"] * 2)

    def test_the_runner_writes_its_temporary_files_into_the_copy(self):
        for name in (".cache", ".vite", ".vite-temp"):
            with self.subTest(name):
                self.setUp()
                self.repo.commit({".gitignore": "node_modules", TEST: f"adds | node_modules/{name}/a.ts | 2"})
                folder = self.repo.path / "node_modules" / name
                folder.mkdir(parents=True)
                (folder / "a.ts").write_text("2")
                self.assertEqual(list(self.run_tests("HEAD", [TEST]).load_failures), [TEST])

    def test_a_nested_node_modules_reaches_the_store_at_the_root(self):
        self.repo.commit({".gitignore": "node_modules", "apps/web/package.json": "{}", "apps/old/package.json": "{}",
                          ".gitattributes": "apps/old export-ignore", TEST: "adds | apps/web/node_modules/lib/a.ts | 2"})
        store = self.repo.path / "node_modules/.store/lib"
        store.mkdir(parents=True)
        (store / "a.ts").write_text("2")
        (self.repo.path / "apps/web/node_modules").mkdir()
        (self.repo.path / "apps/old/node_modules").mkdir()
        (self.repo.path / "apps/web/node_modules/lib").symlink_to("../../../node_modules/.store/lib")
        (self.repo.path / "apps/web/node_modules/gone").symlink_to("nowhere")
        self.assertEqual(self.outcomes("HEAD"), ["passed"])
        self.assertEqual(sorted(os.listdir(self.repo.path / "apps/web/node_modules")), ["gone", "lib"])

    def test_bytes_that_are_no_utf8_stay_different(self):
        path = self.repo.path / "test/names.csv"
        path.parent.mkdir()
        commits = []
        for text in (b"caf\xe9\n", b"caf\xe8\n"):
            path.write_bytes(text)
            commits.append(self.repo.commit({}))
        first, second = [red_run.file_lines(self.worktree, commit, "test/names.csv") for commit in commits]
        self.assertNotEqual(first, second)
        self.assertEqual(json.loads(json.dumps(first)), first)

    def test_a_link_inside_node_modules_is_allowed(self):
        self.repo.commit({".gitignore": "node_modules", TEST: "adds | node_modules/lib/a.ts | 2"})
        store = self.repo.path / "node_modules/.store/lib"
        store.mkdir(parents=True)
        (store / "a.ts").write_text("2")
        (self.repo.path / "node_modules/lib").symlink_to(store)
        self.assertEqual([c.outcome for c in self.run_tests("HEAD", [TEST]).cases], ["passed"])

    def test_git_settings_and_odd_files_do_not_change_the_answer(self):
        names = [f"src/{n}.test.ts" for n in range(8)]
        body = "".join(f"line {n}\n" for n in range(20))
        old = self.repo.commit({**{name: name + "\n" + body for name in names}, "src/a.ts": "one\ftwo\nthree\n"})
        self.repo.commit({name: None for name in names})
        (self.repo.path / "src/a.ts").unlink()
        (self.repo.path / "src/a.ts").symlink_to("b.ts")
        new = self.repo.commit({"src/new/" + name[4:]: name + " moved\n" + body for name in names})
        self.repo.git("config", "diff.renameLimit", "2")
        self.assertEqual(len(red_run.renames(self.worktree, old, new)), 8)
        self.assertEqual(red_run.changed(self.worktree, old, new).get("src/a.ts"), "M")
        self.assertEqual(red_run.file_lines(self.worktree, old, "src/a.ts"), ["one\ftwo", "three"])
        with self.assertRaises(red_run.RunError):
            red_run.file_lines(self.worktree, "no-such-commit", "src/a.ts")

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
