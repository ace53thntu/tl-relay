import datetime
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

SKILLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILLS / "run-plan" / "scripts"))
import merge_config

CONFIG = """
autonomy:
  approve: goal
  merge:
    shop:
      checks:
        - [python3, tests/run.py, --jobs, "4"]
      compare: [sh, scripts/lint.sh]
      protected: ["hooks/**"]
      evaluated: ["skills/**/*.md"]
    docs:
      checks: [["true"]]
"""


def node(kind, value, tag, at):
    return types.SimpleNamespace(id=kind, value=value, tag="tag:yaml.org,2002:" + tag,
                                 start_mark=types.SimpleNamespace(index=at))


def scalar(value, tag="str", at=0):
    return node("scalar", value, tag, at)


def mapping(*pairs):
    return node("mapping", [(scalar(key) if isinstance(key, str) else key, value) for key, value in pairs], "map", 0)


def sequence(*items):
    return node("sequence", list(items), "seq", 0)


def stand_in(documents, data):
    return types.SimpleNamespace(compose_all=lambda text: iter(documents), safe_load=lambda text: data)


class MergeConfigTest(unittest.TestCase):
    def load(self, text=CONFIG, repo="shop"):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "config.yaml"
            path.write_text(text)
            return merge_config.load(str(path), repo)

    def test_a_listed_repository_gets_its_rule(self):
        self.assertEqual(self.load(), merge_config.Rule(
            [["python3", "tests/run.py", "--jobs", "4"]], ["sh", "scripts/lint.sh"], ["hooks/**"], ["skills/**/*.md"]))

    def test_optional_keys_default_to_empty(self):
        self.assertEqual(self.load(repo="docs"), merge_config.Rule([["true"]], [], [], []))

    def test_no_rule_without_the_goal_setting_or_the_repository(self):
        for name, text, repo in (("empty file", "", "shop"), ("no block", "state_dir: x\n", "shop"),
                                 ("gates", CONFIG.replace("approve: goal", "approve: gates"), "shop"),
                                 ("no approve", CONFIG.replace("  approve: goal\n", ""), "shop"),
                                 ("unlisted", CONFIG, "payments"), ("other case", CONFIG, "Shop")):
            with self.subTest(name):
                self.assertIsNone(self.load(text, repo))

    def test_a_wrong_block_raises_and_names_the_key(self):
        for old, new, named in (("approve: goal", "approve: yes please", "approve"),
                                ('protected: ["hooks/**"]', 'protectd: ["hooks/**"]', "protectd"),
                                ('protected: ["hooks/**"]', 'protected: "hooks/**"', "protected"),
                                ('protected: ["hooks/**"]', 'protected: ["./hooks/**"]', "protected"),
                                ("compare: [sh, scripts/lint.sh]", "compare: sh scripts/lint.sh", "compare"),
                                ('- [python3, tests/run.py, --jobs, "4"]', "- python3 tests/run.py", "checks"),
                                ('- [python3, tests/run.py, --jobs, "4"]', "- [python3, 4]", "checks"),
                                ("approve: goal", "approve: [goal", "config.yaml")):
            with self.subTest(new):
                with self.assertRaises(merge_config.ConfigError) as caught:
                    self.load(CONFIG.replace(old, new))
                self.assertIn(named, str(caught.exception))

    def test_a_rule_without_checks_raises(self):
        for new in ('protected: ["a/**"]', "checks: []", "checks: [[]]"):
            with self.subTest(new):
                with self.assertRaises(merge_config.ConfigError) as caught:
                    self.load(CONFIG.replace('checks: [["true"]]', new), "docs")
                self.assertIn("checks", str(caught.exception))

    def test_a_missing_file_raises(self):
        with self.assertRaises(merge_config.ConfigError):
            merge_config.load("/nonexistent/config.yaml", "shop")

    def test_a_block_of_the_wrong_shape_raises(self):
        for text, named in (("- a\n", "config.yaml"), ("autonomy:\n", "autonomy"),
                            ("autonomy: goal\n", "autonomy"), (CONFIG.split("  merge:")[0] + "  merge: []\n", "merge"),
                            (CONFIG.split("    shop:")[0] + "    shop:\n", "shop"),
                            (CONFIG.replace("compare: [sh, scripts/lint.sh]", "compare: []"), "compare"),
                            (CONFIG.replace('["hooks/**"]', '["!hooks/**"]'), "protected"),
                            (CONFIG.replace('["skills/**/*.md"]', "[1]"), "evaluated")):
            with self.subTest(text):
                with self.assertRaises(merge_config.ConfigError) as caught:
                    self.load(text)
                self.assertIn(named, str(caught.exception))

    def test_pyyaml_reads_the_file_when_it_imports(self):
        data = {"autonomy": {"approve": "goal", "merge": {"shop": {"checks": [["true"]]}}}}
        with mock.patch.dict(sys.modules, {"yaml": stand_in([mapping()], data)}):
            self.assertEqual(self.load(), merge_config.Rule([["true"]], [], [], []))

    def test_pyyaml_refuses_what_the_ruby_reader_refuses(self):
        twice = mapping(("protected", scalar("a")), ("protected", scalar("b")))
        merged = mapping(("<<", mapping()))
        tagged = mapping((scalar("x", "merge"), mapping()))
        for name, documents, named in (("repeated", [mapping(("shop", twice))], "protected"),
                                       ("repeated in a list", [sequence(twice)], "protected"),
                                       ("merge key", [sequence(merged)], "<<"),
                                       ("merge tag", [tagged], "<<"),
                                       ("two documents", [mapping(), mapping()], "one document")):
            with self.subTest(name), mock.patch.dict(sys.modules, {"yaml": stand_in(documents, {})}):
                with self.assertRaises(merge_config.ConfigError) as caught:
                    self.load()
                self.assertIn(named, str(caught.exception))

    def test_pyyaml_refuses_anything_but_strings_under_autonomy(self):
        def block(value):
            return mapping(("autonomy", mapping(("merge", mapping(("shop", mapping(("protected", value))))))))

        day = scalar("2027-1-2", "timestamp")
        for name, document, named in (
                ("date", block(sequence(day)), "protected"),
                ("number key", mapping(("autonomy", mapping((scalar("010", "int"), scalar("x"))))), "autonomy"),
                ("null", mapping(("autonomy", scalar("", "null"))), "autonomy"),
                ("explicit tag", block(sequence(scalar("a", at=1))), "protected"),
                ("tagged top key", mapping((scalar("YXV0b25vbXk=", "binary", at=1), mapping())), "tag")):
            with self.subTest(name), mock.patch.dict(sys.modules, {"yaml": stand_in([document], {})}):
                with self.assertRaises(merge_config.ConfigError) as caught:
                    self.load("\n!x")
                self.assertIn(named, str(caught.exception))

    def test_pyyaml_tolerates_dates_and_other_keys_outside_autonomy(self):
        day = datetime.date(2027, 1, 2)
        data = {day: day, 8: None, "autonomy": {"approve": "goal", "merge": {"shop": {"checks": [["true"]]}}}}
        document = mapping((scalar("2027-01-02", "timestamp"), scalar("2027-01-02", "timestamp")),
                           (scalar("010", "int"), scalar("", "null")))
        with mock.patch.dict(sys.modules, {"yaml": stand_in([document], data)}):
            self.assert_loads(CONFIG, merge_config.Rule([["true"]], [], [], []))

    def test_no_yaml_reader_raises(self):
        with mock.patch.dict(sys.modules, {"yaml": None}), mock.patch.dict(os.environ, {"PATH": ""}), \
                mock.patch.object(merge_config, "SYSTEM_RUBY", "/nonexistent/ruby", create=True):
            with self.assertRaises(merge_config.ConfigError) as caught:
                self.load()
        self.assertIn("ruby", str(caught.exception))

    def assert_loads(self, text, rule):
        try:
            loaded = self.load(text)
        except merge_config.ConfigError as error:
            self.fail(str(error))
        self.assertEqual(loaded, rule)


class RubyReaderTest(unittest.TestCase):
    load = MergeConfigTest.load
    assert_loads = MergeConfigTest.assert_loads

    def setUp(self):
        patched = mock.patch.dict(sys.modules, {"yaml": None})
        patched.start()
        self.addCleanup(patched.stop)

    def assert_refused(self, text, named):
        with self.assertRaises(merge_config.ConfigError) as caught:
            self.load(text)
        self.assertIn(named, str(caught.exception))

    def test_a_repeated_key_raises_and_is_named(self):
        protected = '      protected: ["hooks/**"]\n'
        for name, text, named in (
                ("rule key", CONFIG.replace(protected, protected + "      protected: []\n"), "protected"),
                ("quoted", CONFIG.replace(protected, protected + '      "protected": []\n'), "protected"),
                ("alias key", "k: &k protected\n" + CONFIG.replace(protected, protected + "      *k : []\n"),
                 "protected"),
                ("repository", CONFIG + "    shop:\n      checks: [[\"true\"]]\n", "shop"),
                ("block", CONFIG + "autonomy:\n  approve: goal\n", "autonomy"),
                ("approve", CONFIG.replace("approve: goal", "approve: gates\n  approve: goal"), "approve")):
            with self.subTest(name):
                self.assert_refused(text, "repeated key: " + named)

    def test_a_merge_key_raises(self):
        protected = '      protected: ["hooks/**"]\n'
        defaults = "defaults: &defaults\n  protected: []\n"
        for name, text in (("after", defaults + CONFIG.replace(protected, protected + "      <<: *defaults\n")),
                           ("quoted", defaults + CONFIG.replace(protected, protected + '      "<<": *defaults\n')),
                           ("outside the block", defaults + "other:\n  <<: *defaults\n" + CONFIG)):
            with self.subTest(name):
                self.assert_refused(text, "<<")

    def test_plain_anchors_and_aliases_are_read(self):
        text = CONFIG.replace('["hooks/**"]', '&paths ["hooks/**"]').replace('["skills/**/*.md"]', "*paths")
        self.assert_loads(text, merge_config.Rule(
            [["python3", "tests/run.py", "--jobs", "4"]], ["sh", "scripts/lint.sh"], ["hooks/**"], ["hooks/**"]))

    def test_anything_but_one_document_raises(self):
        for name, tail, named in (("second document", "---\nautonomy: {approve: gates}\n", "one document"),
                                  ("broken after an end marker", "...\n[broken\n", "config.yaml"),
                                  ("broken after a start marker", "---\n[broken\n", "config.yaml")):
            with self.subTest(name):
                self.assert_refused(CONFIG + tail, named)

    def test_a_file_without_content_has_no_rule(self):
        for text in ("", "# nothing yet\n", "---\n"):
            with self.subTest(text):
                self.assert_loads(text, None)

    def test_anything_but_a_string_under_autonomy_raises(self):
        protected = '      protected: ["hooks/**"]\n'
        check = '- [python3, tests/run.py, --jobs, "4"]'
        for name, repo, text, named in (
                ("date pattern", "shop", CONFIG.replace('["hooks/**"]', "[2027-1-2]"), "protected"),
                ("date through an alias", "shop",
                 "days: &days [2027-1-2]\n" + CONFIG.replace('["hooks/**"]', "*days"), "protected"),
                ("binary key", "shop", CONFIG.replace(protected, protected + "      !!binary cHJvdGVjdGVk: []\n"),
                 "shop"),
                ("boolean repository", "true", CONFIG.replace("    docs:", "    yes:"), "merge"),
                ("octal repository", "8", CONFIG.replace("    docs:", "    010:"), "merge"),
                ("two boolean repositories", "true",
                 CONFIG.replace("    docs:", "    true:") + "    yes:\n      checks: [[x]]\n", "merge"),
                ("number in a command", "shop", CONFIG.replace(check, "- [python3, 4]"), "checks"),
                ("null in a command", "shop", CONFIG.replace(check, "- [python3, ~]"), "checks"),
                ("tagged command part", "shop", CONFIG.replace(check, "- [!!str python3]"), "checks"),
                ("tagged list", "shop", CONFIG.replace('["hooks/**"]', '!!seq ["hooks/**"]'), "protected"),
                ("tagged approve", "shop", CONFIG.replace("approve: goal", "approve: !!str goal"), "approve"),
                ("boolean approve", "shop", CONFIG.replace("approve: goal", "approve: off"), "approve")):
            with self.subTest(name):
                with self.assertRaises(merge_config.ConfigError) as caught:
                    self.load(text, repo)
                self.assertIn(named, str(caught.exception))

    def test_a_second_autonomy_block_cannot_hide_behind_a_tag_or_an_alias(self):
        gates = CONFIG.replace("approve: goal", "approve: gates")
        block = ":\n  approve: goal\n  merge: {shop: {checks: [[x]]}}\n"
        for name, text, named in (("binary", gates + "!!binary YXV0b25vbXk=" + block, "tag"),
                                  ("tagged string", gates + "!!str autonomy" + block, "repeated key"),
                                  ("alias", "k: &k autonomy\n" + gates + "*k " + block, "repeated key"),
                                  ("alias of a tag", "k: &k !!binary YXV0b25vbXk=\n" + gates + "*k " + block, "tag")):
            with self.subTest(name):
                self.assert_refused(text, named)

    def test_other_autonomy_keys_are_tolerated(self):
        extra = "  self_edit: true\n  since: 2027-01-02\n  ratio: .nan\n  limits: [1, ~, !!str x]\n  8: x\n"
        self.assert_loads(CONFIG.replace("  merge:\n", extra + "  merge:\n"), self.load())

    def test_a_tagged_key_cannot_replace_approve(self):
        text = CONFIG.replace("approve: goal", "approve: gates\n  !!binary YXBwcm92ZQ==: goal")
        self.assert_refused(text, "tag")

    def test_a_quoted_value_stays_as_written(self):
        text = CONFIG.replace('["hooks/**"]', '["2027-1-2", "yes", "010"]')
        self.assert_loads(text, merge_config.Rule(
            [["python3", "tests/run.py", "--jobs", "4"]], ["sh", "scripts/lint.sh"], ["2027-1-2", "yes", "010"],
            ["skills/**/*.md"]))

    def test_dates_and_other_keys_outside_autonomy_are_tolerated(self):
        text = ("reviewed: 2027-01-02\nat: 2027-01-02 10:00:00 +07:00\n2027-01-03: x\nyes: .nan\n"
                "010: ~\n:symbol: !!str x\n") + CONFIG
        self.assert_loads(text, self.load())

    @unittest.skipUnless(os.path.exists("/usr/bin/ruby"), "no system ruby")
    def test_the_system_ruby_wins_over_a_shim_on_the_path(self):
        with tempfile.TemporaryDirectory() as temp:
            shim = pathlib.Path(temp) / "ruby"
            shim.write_text("#!/bin/sh\nexit 1\n")
            shim.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": temp + os.pathsep + os.environ["PATH"]}):
                self.assert_loads("", None)

    def test_the_ruby_on_the_path_serves_without_a_system_ruby(self):
        with mock.patch.object(merge_config, "SYSTEM_RUBY", "/nonexistent/ruby", create=True):
            self.assert_loads("", None)


if __name__ == "__main__":
    unittest.main()
