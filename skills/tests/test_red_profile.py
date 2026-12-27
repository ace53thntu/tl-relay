import json
import pathlib
import sys
import tempfile
import unittest

SKILLS = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILLS / "run-plan" / "scripts"))
import red_profile

ENTRY = {
    "runner": "vitest",
    "command": ["node", "vitest.mjs", "--outputFile={report}", "{files}"],
    "source": ["src/**/*.ts", "!**/*.d.ts"],
    "tests": ["**/*.test.ts", "**/__tests__/**", "test/**"],
    "run": ["src/**/*.test.ts"],
    "skip": ["**/*.integration.*"],
}


class RedProfileTest(unittest.TestCase):
    def load(self, **changes):
        data = {key: value for key, value in {**ENTRY, **changes}.items() if value is not None}
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "red-check.json"
            path.write_text(json.dumps(data))
            return red_profile.load(str(path))

    def test_patterns(self):
        for path, patterns, expected in (
                ("src/a.ts", ["src/**/*.ts"], True),
                ("src/a/b/c.ts", ["src/**/*.ts"], True),
                ("lib/src/a.ts", ["src/**/*.ts"], False),
                ("a.test.ts", ["**/*.test.ts"], True),
                ("test/a/b.json", ["test/**"], True),
                ("tests/a.ts", ["test/**"], False),
                ("src/a/b.ts", ["src/*.ts"], False),
                ("src/ab.ts", ["src/a?.ts"], True),
                ("src/axts", ["src/a.ts"], False),
                ("src/a.d.ts", ["!**/*.d.ts", "src/**/*.ts"], False)):
            with self.subTest(path=path, patterns=patterns):
                self.assertIs(red_profile.matches(path, patterns), expected)

    def test_kind_of_each_file(self):
        profile = self.load()
        kinds = {path: (profile.is_source(path), profile.is_test(path), profile.is_runnable(path), profile.is_unrun_test(path))
                 for path in ("src/a.ts", "src/a.d.ts", "src/a.test.ts", "src/a.integration.test.ts",
                              "test/a.test.ts", "src/__tests__/helper.ts", "docs/a.md")}
        self.assertEqual(kinds, {
            "src/a.ts": (True, False, False, False),
            "src/a.d.ts": (False, False, False, False),
            "src/a.test.ts": (False, True, True, False),
            "src/a.integration.test.ts": (False, True, False, True),
            "test/a.test.ts": (False, True, False, True),
            "src/__tests__/helper.ts": (False, True, False, False),
            "docs/a.md": (False, False, False, False)})

    def test_skip_is_optional(self):
        self.assertEqual(self.load(skip=None).skip, [])

    def test_a_wrong_profile_raises(self):
        for changes, text in (({"runner": "jest"}, "jest"), ({"source": None}, "source"), ({"run": []}, "run"),
                              ({"tests": "**"}, "tests"), ({"surce": ["x"]}, "surce"),
                              ({"command": ["node", "{report}"]}, "{files}"), ({"command": ["node", "{files}"]}, "{report}")):
            with self.subTest(changes):
                with self.assertRaises(red_profile.ProfileError) as caught:
                    self.load(**changes)
                self.assertIn(text, str(caught.exception))

    def test_a_pattern_that_can_never_match_raises(self):
        for key, value in (("source", ["src/**/*.{ts,tsx}"]), ("source", ["./src/**"]), ("tests", ["/test/**"]), ("run", ["src/"]),
                           ("skip", ["!./a"]), ("source", ["!**/*.d.ts"]), ("tests", ["!a"]), ("run", ["!a"])):
            with self.subTest(key=key, value=value):
                with self.assertRaises(red_profile.ProfileError) as caught:
                    self.load(**{key: value})
                self.assertIn(key, str(caught.exception))

    def test_brackets_and_line_breaks_are_ordinary_text(self):
        self.assertIs(red_profile.matches("src/a[1].ts", ["src/a[1].ts"]), True)
        self.assertIs(red_profile.matches("test/a\nb.ts", ["test/**"]), True)

    def test_a_file_that_is_missing_or_no_json_object_raises(self):
        with tempfile.TemporaryDirectory() as temp:
            path = pathlib.Path(temp) / "red-check.json"
            with self.assertRaises(red_profile.ProfileError):
                red_profile.load(str(path))
            for text in ("{", "[]"):
                path.write_text(text)
                with self.subTest(text), self.assertRaises(red_profile.ProfileError):
                    red_profile.load(str(path))


if __name__ == "__main__":
    unittest.main()
