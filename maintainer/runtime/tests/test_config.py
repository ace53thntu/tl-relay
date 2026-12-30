import os
import pathlib
import re
import tempfile
import unittest
import unittest.mock

import fixture
from runtime import config


class Config(unittest.TestCase):
    def test_merge_home_wins_and_lists_replace(self):
        repo = {"git": {"branch_pattern": "a", "worktree_root": "/r"}, "x": [1, 2]}
        home = {"git": {"worktree_root": "/h"}, "x": [3]}
        self.assertEqual(
            config.merge(repo, home),
            {"git": {"branch_pattern": "a", "worktree_root": "/h"}, "x": [3]},
        )

    def test_merge_treats_a_home_null_as_absent(self):
        self.assertEqual(config.merge({"git": {"a": 1}}, {"git": None, "new": None}), {"git": {"a": 1}, "new": None})

    def test_a_malformed_file_is_a_config_error_naming_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "tl-relay.yaml").write_text("a: [1\n")
            with self.assertRaisesRegex(config.ConfigError, "tl-relay.yaml"):
                config._read(pathlib.Path(tmp) / "tl-relay.yaml")

    def test_merge_does_not_mutate_its_inputs(self):
        repo = {"git": {"a": 1}}
        config.merge(repo, {"git": {"b": 2}})
        self.assertEqual(repo, {"git": {"a": 1}})

    def test_load_merges_both_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = pathlib.Path(tmp) / "repo", pathlib.Path(tmp) / "home"
            (repo / "maintainer").mkdir(parents=True)
            home.mkdir()
            (repo / "maintainer" / "tl-relay.yaml").write_text("git:\n  branch_pattern: a\n")
            (home / "tl-relay.yaml").write_text("git:\n  worktree_root: /h\n")
            self.assertEqual(config.load(repo, home), {"git": {"branch_pattern": "a", "worktree_root": "/h"}})

    def test_load_reads_the_repo_config_under_maintainer(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = pathlib.Path(tmp) / "repo", pathlib.Path(tmp) / "home"
            (repo / "maintainer").mkdir(parents=True)
            (repo / "maintainer" / "tl-relay.yaml").write_text("tracker:\n  kind: jira\n")
            (repo / "tl-relay.yaml").write_text("tracker:\n  kind: wrong\n")
            self.assertEqual(config.load(repo, home), {"tracker": {"kind": "jira"}})

    def test_load_without_home_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = pathlib.Path(tmp) / "repo", pathlib.Path(tmp) / "home"
            (repo / "maintainer").mkdir(parents=True)
            (repo / "maintainer" / "tl-relay.yaml").write_text("a: 1\n")
            self.assertEqual(config.load(repo, home), {"a": 1})

    def test_load_rejects_a_list_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = pathlib.Path(tmp) / "repo", pathlib.Path(tmp) / "home"
            (repo / "maintainer").mkdir(parents=True)
            (repo / "maintainer" / "tl-relay.yaml").write_text("- a\n- b\n")
            with self.assertRaises(config.ConfigError) as caught:
                config.load(repo, home)
            self.assertEqual(str(caught.exception), "%s: the top level must be a mapping" % (repo / "maintainer" / "tl-relay.yaml"))

    def test_default_home_prefers_tl_relay_home(self):
        with unittest.mock.patch.dict(os.environ, {"TL_RELAY_HOME": "/x/new"}):
            self.assertEqual(config.default_home(), pathlib.Path("/x/new"))

    def test_an_empty_tl_relay_home_uses_the_default_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            with unittest.mock.patch.dict(os.environ, {"TL_RELAY_HOME": "", "AI_SDLC_HOME": "/x/old"}), \
                    unittest.mock.patch.object(pathlib.Path, "home", return_value=tmp):
                self.assertEqual(config.default_home(), tmp / ".tl-relay")

    def test_default_home_without_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            with unittest.mock.patch.dict(os.environ), unittest.mock.patch.object(pathlib.Path, "home", return_value=tmp):
                os.environ.pop("TL_RELAY_HOME", None)
                os.environ.pop("AI_SDLC_HOME", None)
                self.assertEqual(config.default_home(), tmp / ".tl-relay")
                (tmp / ".ai-sdlc").mkdir()
                self.assertEqual(config.default_home(), tmp / ".tl-relay")

    def test_default_repo(self):
        with unittest.mock.patch.dict(os.environ, {"TL_RELAY_REPO": "/x/repo"}):
            self.assertEqual(config.default_repo(), pathlib.Path("/x/repo"))
        with unittest.mock.patch.dict(os.environ, {}):
            os.environ.pop("TL_RELAY_REPO", None)
            self.assertTrue((config.default_repo() / "maintainer" / "runtime" / "config.py").is_file())

    def test_load_ignores_an_old_home_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo, home = pathlib.Path(tmp) / "repo", pathlib.Path(tmp) / "home"
            (repo / "maintainer").mkdir(parents=True)
            home.mkdir()
            (home / "ai-sdlc.yaml").write_text("project: {name: old}\n")
            self.assertEqual(config.load(repo, home), {})

    def _file(self, tmp, text):
        path = pathlib.Path(tmp) / "tl-relay.yaml"
        path.write_text(text)
        return path

    def test_a_non_mapping_block_is_a_config_error_naming_file_and_key(self):
        for key in config.MAPPING_BLOCKS:
            for value in ("just-a-string", "[a, b]", "[]"):
                with self.subTest(key=key, value=value), tempfile.TemporaryDirectory() as tmp:
                    path = self._file(tmp, "%s: %s\n" % (key, value))
                    with self.assertRaisesRegex(config.ConfigError, "%s: %s must be a mapping" % (re.escape(str(path)), key)):
                        config._read(path)

    def test_an_empty_block_still_loads(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(config._read(self._file(tmp, "git:\nproject: {}\n")), {"git": None, "project": {}})

    def test_the_tracked_configs_still_load(self):
        repo = pathlib.Path(__file__).resolve().parents[2]
        for name in ("tl-relay.yaml", "tl-relay.example.yaml"):
            with self.subTest(name=name):
                config._read(repo / name)

    def test_the_example_holds_only_keys_the_tooling_reads(self):
        repo = pathlib.Path(__file__).resolve().parents[2]
        doc = config._read(repo / "tl-relay.example.yaml")
        self.assertEqual(doc["apiVersion"], "tl-relay/v1")
        self.assertEqual(sorted(doc), ["apiVersion", "install", "kind", "project"])

    def test_the_block_list(self):
        self.assertEqual(config.MAPPING_BLOCKS, ("project", "install", "tracker", "neutrality"))


class ProtectedCheckouts(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(config, "protected_checkouts"))

    def test_a_missing_or_null_list_is_empty(self):
        self.assertEqual(config.protected_checkouts({}), [])
        self.assertEqual(config.protected_checkouts({"protected_checkouts": None}), [])

    def test_paths_lose_the_tilde_and_the_trailing_slash(self):
        with unittest.mock.patch.dict(os.environ, {"HOME": "/home/x"}):
            self.assertEqual(config.protected_checkouts({"protected_checkouts": ["~/hub/", "/w/hub"]}), ["/home/x/hub", "/w/hub"])

    def test_any_other_value_is_a_config_error(self):
        for value in ("/w/hub", ["hub"], [1], {"a": "/w"}, [""]):
            with self.subTest(value=value), self.assertRaisesRegex(config.ConfigError, "protected_checkouts must be a list of absolute paths"):
                config.protected_checkouts({"protected_checkouts": value})


class CommitGuard(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(config, "commit_guard"))

    def test_a_missing_or_null_block_is_none(self):
        self.assertIsNone(config.commit_guard({}))
        self.assertIsNone(config.commit_guard({"commit_guard": None}))

    def test_missing_values_are_empty(self):
        self.assertEqual(config.commit_guard({"commit_guard": {"owner": "acme-org"}}), {
            "owner": "acme-org", "ticket_prefix": "", "cherry_pick_prefix": "", "other_subjects": [], "epic_titles": [],
            "protected_branches": [], "translations": [], "local_folders": [], "denied_texts": {}})

    def test_a_wrong_value_names_its_key(self):
        for block, key in (([], "commit_guard must be"), ({}, "commit_guard.owner"), ({"owner": ""}, "commit_guard.owner"),
                           ({"owner": "a", "ticket_prefix": 1}, "commit_guard.ticket_prefix"),
                           ({"owner": "a", "translations": "x"}, "commit_guard.translations"),
                           ({"owner": "a", "local_folders": [1]}, "commit_guard.local_folders"),
                           ({"owner": "a", "epic_titles": "x"}, "commit_guard.epic_titles must"),
                           ({"owner": "a", "denied_texts": {"a": "b"}}, "commit_guard.denied_texts must"),
                           ({"owner": "a", "tiket": "x"}, "commit_guard.tiket")):
            with self.subTest(block=block), self.assertRaisesRegex(config.ConfigError, key):
                config.commit_guard({"commit_guard": block})


class CommandGuard(unittest.TestCase):
    def setUp(self):
        self.assertTrue(hasattr(config, "command_guard"))

    def test_a_missing_or_null_block_is_none(self):
        self.assertIsNone(config.command_guard({}))
        self.assertIsNone(config.command_guard({"command_guard": None}))

    def test_missing_values_are_empty(self):
        self.assertEqual(config.command_guard({"command_guard": {}}), {
            "limited_tests": [], "max_workers": 1, "confirm": [], "repo_scripts": {}, "accounts": {},
            "worktree_root": "", "keep_worktrees": [], "lint_before": {}, "page_switches": False})

    def test_a_wrong_value_names_its_key(self):
        for block, key in (([], "command_guard must be"), ({"limited_tests": "jest"}, "command_guard.limited_tests"),
                           ({"max_workers": 0}, "command_guard.max_workers"), ({"max_workers": True}, "command_guard.max_workers"),
                           ({"max_workers": "4"}, "command_guard.max_workers"), ({"confirm": ["acme-cli"]}, "command_guard.confirm"), ({"repo_scripts": ["a"]}, "command_guard.repo_scripts"),
                           ({"repo_scripts": {"a": "lint"}}, "command_guard.repo_scripts"), ({"test": []}, "command_guard.test"),
                           ({"accounts": ["a"]}, "command_guard.accounts"), ({"accounts": {"a": 1}}, "command_guard.accounts"),
                           ({"worktree_root": 5}, "command_guard.worktree_root"), ({"worktree_root": "a/b"}, "command_guard.worktree_root"),
                           ({"page_switches": "yes"}, "command_guard.page_switches must"), ({"keep_worktrees": "a"}, "command_guard.keep_worktrees must"),
                           ({"lint_before": {"a push": "b.py"}}, "command_guard.lint_before"), ({"lint_before": []}, "command_guard.lint_before")):
            with self.subTest(block=block), self.assertRaisesRegex(config.ConfigError, key):
                config.command_guard({"command_guard": block})


if __name__ == "__main__":
    unittest.main()
