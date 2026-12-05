import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watch


def row(repo, n):
    return {"repository": {"nameWithOwner": repo}, "number": n, "title": "t%d" % n,
            "author": {"login": "alice"}, "url": "https://example.invalid/%d" % n}


class WatchTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = pathlib.Path(tmp.name) / "a" / "b" / "seen.json"

    def test_first_poll_reports_whole_queue(self):
        ev = watch.poll_once(self.state, [row("o/r", 1), row("o/r", 2)])
        self.assertEqual([p["number"] for p in ev["prs"]], [1, 2])
        self.assertEqual(ev["prs"][0], {"repo": "o/r", "number": 1, "title": "t1", "author": "alice",
                                        "url": "https://example.invalid/1"})

    def test_unchanged_queue_reports_nothing(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        self.assertIsNone(watch.poll_once(self.state, [row("o/r", 1)]))

    def test_only_new_prs_are_reported(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        ev = watch.poll_once(self.state, [row("o/r", 1), row("o/x", 1)])
        self.assertEqual([p["repo"] for p in ev["prs"]], ["o/x"])

    def test_duplicate_rows_reported_once(self):
        ev = watch.poll_once(self.state, [row("o/r", 1), row("o/r", 1)])
        self.assertEqual(len(ev["prs"]), 1)

    def test_pr_that_left_and_returned_is_new(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        watch.poll_once(self.state, [])
        ev = watch.poll_once(self.state, [row("o/r", 1)])
        self.assertEqual([p["number"] for p in ev["prs"]], [1])

    def test_seen_file_holds_sorted_keys(self):
        watch.poll_once(self.state, [row("o/r", 2), row("o/r", 1)])
        self.assertEqual(json.loads(self.state.read_text()), {"queue": ["o/r#1", "o/r#2"]})

    def test_malformed_seen_counts_as_first_poll(self):
        self.state.parent.mkdir(parents=True, exist_ok=True)
        self.state.write_text("{not json")
        ev = watch.poll_once(self.state, [row("o/r", 1)])
        self.assertEqual(len(ev["prs"]), 1)

    def test_empty_first_poll_reports_nothing(self):
        self.assertIsNone(watch.poll_once(self.state, []))
        self.assertEqual(json.loads(self.state.read_text()), {"queue": []})

    def test_save_creates_parent_dir(self):
        watch.save_seen(self.state, {"o/r#1"})
        self.assertEqual(watch.load_seen(self.state), {"o/r#1"})


if __name__ == "__main__":
    unittest.main()
