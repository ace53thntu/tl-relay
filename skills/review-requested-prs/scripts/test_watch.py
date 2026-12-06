import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import watch


def row(repo, n, created="2099-01-01T00:00:00Z"):
    return {"repository": {"nameWithOwner": repo}, "number": n, "title": "t%d" % n,
            "author": {"login": "alice"}, "url": "https://example.invalid/%d" % n, "createdAt": created}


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

    def test_search_passes_limit_100(self):
        with mock.patch("watch.subprocess.run") as r:
            r.return_value = mock.Mock(stdout="[]")
            watch.search()
        self.assertEqual(r.call_args.args[0], ["gh", "search", "prs", "--review-requested=@me", "--state=open",
                                                "--limit", "100", "--json", "repository,number,title,author,url,createdAt"])
        self.assertEqual(r.call_args.kwargs["encoding"], "utf-8")

    def test_search_uses_timeout_120(self):
        with mock.patch("watch.subprocess.run") as r:
            r.return_value = mock.Mock(stdout="[]")
            watch.search()
        self.assertEqual(r.call_args.kwargs["timeout"], 120)

    def test_run_prints_one_line_per_new_batch(self):
        out = io.StringIO()
        batches = iter([[row("o/r", 1)], [row("o/r", 1)], [row("o/r", 1), row("o/r", 2)]])
        watch.run(self.state, 0, rounds=3, search_fn=lambda: next(batches), sleep=lambda s: None, out=out)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([[p["number"] for p in l["prs"]] for l in lines], [[1], [2]])

    def test_search_failure_prints_error_and_keeps_seen(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        before = self.state.read_text()
        def boom():
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 401")
        out = io.StringIO()
        watch.run(self.state, 0, rounds=2, search_fn=boom, sleep=lambda s: None, out=out)
        self.assertEqual([json.loads(l) for l in out.getvalue().splitlines()],
                         [{"event": "error", "message": "HTTP 401"}] * 2)
        self.assertEqual(self.state.read_text(), before)

    def test_search_timeout_prints_error(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        before = self.state.read_text()
        def boom():
            raise subprocess.TimeoutExpired(["gh"], 120, stderr=b"warn\n")
        out = io.StringIO()
        watch.run(self.state, 0, rounds=1, search_fn=boom, sleep=lambda s: None, out=out)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["event"], "error")
        self.assertNotIn("warn", lines[0]["message"])
        self.assertEqual(self.state.read_text(), before)

    def test_malformed_row_prints_error_and_keeps_seen(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        before = self.state.read_text()
        out = io.StringIO()
        watch.run(self.state, 0, rounds=1, search_fn=lambda: [{"number": 2}], sleep=lambda s: None, out=out)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["event"], "error")
        self.assertTrue(lines[0]["message"].startswith("malformed search row: "))
        self.assertEqual(self.state.read_text(), before)

    def test_save_failure_prints_error_and_loop_goes_on(self):
        out = io.StringIO()
        with mock.patch("watch.save_seen", side_effect=OSError("disk full")):
            watch.run(self.state, 0, rounds=2, search_fn=lambda: [row("o/r", 1)], sleep=lambda s: None, out=out)
        self.assertEqual([json.loads(l) for l in out.getvalue().splitlines()],
                         [{"event": "error", "message": "disk full"}] * 2)

    def test_run_sleeps_between_rounds_only(self):
        slept = []
        watch.run(self.state, 300, rounds=3, search_fn=lambda: [], sleep=slept.append, out=io.StringIO())
        self.assertEqual(slept, [300, 300])

    def test_main_defaults_interval_to_300(self):
        with mock.patch("watch.run") as r:
            self.assertEqual(watch.main(["--state", str(self.state)]), 0)
        self.assertEqual(r.call_args.args[:2], (self.state, 300.0))

    def test_fresh_first_round_reports_whole_queue(self):
        watch.save_seen(self.state, {"o/r#1"})
        out = io.StringIO()
        watch.run(self.state, 0, rounds=2, search_fn=lambda: [row("o/r", 1)], sleep=lambda s: None, out=out,
                  fresh=True)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([[p["number"] for p in l["prs"]] for l in lines], [[1]])

    def test_main_passes_fresh(self):
        with mock.patch("watch.run") as r:
            watch.main(["--state", str(self.state), "--fresh"])
        self.assertIs(r.call_args.kwargs["fresh"], True)

    def test_fresh_start_survives_failed_rounds_and_rearm(self):
        watch.save_seen(self.state, {"o/r#1"})
        def boom():
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")
        watch.run(self.state, 0, rounds=2, search_fn=boom, sleep=lambda s: None, out=io.StringIO(), fresh=True)
        self.assertFalse(self.state.exists())
        out = io.StringIO()
        watch.run(self.state, 0, rounds=1, search_fn=lambda: [row("o/r", 1)], sleep=lambda s: None, out=out)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([[p["number"] for p in l["prs"]] for l in lines], [[1]])

    def test_fresh_with_missing_seen_is_no_error(self):
        out = io.StringIO()
        watch.run(self.state, 0, rounds=1, search_fn=lambda: [], sleep=lambda s: None, out=out, fresh=True)
        self.assertEqual(out.getvalue(), "")

    def test_fresh_delete_failure_prints_error_and_keeps_polling(self):
        watch.save_seen(self.state, {"o/r#1"})
        out = io.StringIO()
        with mock.patch("watch.os.unlink", side_effect=PermissionError("denied")):
            watch.run(self.state, 0, rounds=1, search_fn=lambda: [row("o/r", 1)], sleep=lambda s: None, out=out,
                      fresh=True)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual(lines[0], {"event": "error", "message": "denied"})
        self.assertEqual([p["number"] for p in lines[1]["prs"]], [1])
        self.assertEqual(len(lines), 2)

    def test_main_rejects_bad_interval(self):
        for value in ["0", "-5", "nan", "inf"]:
            with self.subTest(value=value):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        watch.main(["--state", str(self.state), "--interval", value])

    NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)

    def test_recent_keeps_rows_inside_window(self):
        rows = [row("o/r", 1, "2026-12-05T12:00:00Z"), row("o/r", 2, "2026-12-03T11:59:59Z"),
                row("o/r", 3, "2026-12-03T12:00:00Z")]
        self.assertEqual([r["number"] for r in watch.recent(rows, 3, self.NOW)], [1, 3])

    def test_run_reports_only_recent_prs(self):
        out = io.StringIO()
        rows = [row("o/r", 1, "2022-06-07T10:14:19Z"), row("o/r", 2, "2026-12-06T08:00:00Z")]
        watch.run(self.state, 0, rounds=1, search_fn=lambda: rows, sleep=lambda s: None, out=out,
                  clock=lambda: self.NOW)
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        self.assertEqual([[p["number"] for p in l["prs"]] for l in lines], [[2]])
        self.assertEqual(json.loads(self.state.read_text()), {"queue": ["o/r#2"]})

    def test_bad_created_at_prints_error_and_keeps_seen(self):
        watch.poll_once(self.state, [row("o/r", 1)])
        before = self.state.read_text()
        bad_rows = {"missing": {k: v for k, v in row("o/r", 2).items() if k != "createdAt"},
                    "unparsable": row("o/r", 2, "yesterday")}
        for name, bad in bad_rows.items():
            with self.subTest(name):
                out = io.StringIO()
                watch.run(self.state, 0, rounds=1, search_fn=lambda: [bad], sleep=lambda s: None, out=out,
                          clock=lambda: self.NOW)
                lines = [json.loads(l) for l in out.getvalue().splitlines()]
                self.assertEqual(len(lines), 1)
                self.assertEqual(lines[0]["event"], "error")
                self.assertTrue(lines[0]["message"].startswith("malformed search row: "))
                self.assertEqual(self.state.read_text(), before)

    def test_main_passes_max_age_days(self):
        for argv, expected in [([], 3.0), (["--max-age-days", "7"], 7.0)]:
            with self.subTest(argv=argv):
                with mock.patch("watch.run") as r:
                    watch.main(["--state", str(self.state)] + argv)
                self.assertEqual(r.call_args.kwargs["max_age_days"], expected)

    def test_main_rejects_bad_max_age_days(self):
        for value in ["0", "-5", "nan", "inf"]:
            with self.subTest(value=value):
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    with self.assertRaises(SystemExit):
                        watch.main(["--state", str(self.state), "--max-age-days", value])
                self.assertIn("positive finite number", err.getvalue())


if __name__ == "__main__":
    unittest.main()
