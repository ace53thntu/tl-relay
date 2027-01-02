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
        yaml = types.SimpleNamespace(safe_load=lambda text: {"autonomy": {"approve": "goal", "merge": {
            text: {"checks": [["true"]]}}}})
        with mock.patch.dict(sys.modules, {"yaml": yaml}):
            self.assertEqual(self.load("shop", "shop"), merge_config.Rule([["true"]], [], [], []))

    def test_no_yaml_reader_raises(self):
        with mock.patch.dict(sys.modules, {"yaml": None}), mock.patch.dict(os.environ, {"PATH": ""}):
            with self.assertRaises(merge_config.ConfigError) as caught:
                self.load()
        self.assertIn("ruby", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
