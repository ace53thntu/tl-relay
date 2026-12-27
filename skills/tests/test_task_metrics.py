from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "run-plan" / "scripts" / "task_metrics.py"
spec = importlib.util.spec_from_file_location("task_metrics", SCRIPT)
tm = importlib.util.module_from_spec(spec); spec.loader.exec_module(tm)


def stamp(second):
    return f"2026-01-02T03:{second // 60:02d}:{second % 60:02d}.000Z"


def prompt(second, text):
    return {"type": "user", "timestamp": stamp(second), "message": {"role": "user", "content": text}}


def reply(second, message_id, tokens, model="claude-sonnet-5"):
    fields = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
    return {"type": "assistant", "timestamp": stamp(second),
            "message": {"id": message_id, "model": model, "usage": dict(zip(fields, tokens))}}


def tool_result(second):
    return {"type": "user", "timestamp": stamp(second),
            "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}}


class MetricsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        self.config = root / "claude"
        self.projects = self.config / "projects"
        self.run_dir = root / "plan-runs" / "alpha"
        self.run_dir.mkdir(parents=True)

    def build_prompt(self, *tasks, run="alpha"):
        return f"Workspace: /x/plan-runs/{run}. Read " + ", ".join(f"task-{task}-brief.md" for task in tasks)

    def review_prompt(self, *tasks):
        return self.build_prompt(*tasks) + " and review-1a2b3c4..5d6e7f8.diff"

    def agent(self, name, *entries, parent=None, folder="p/s/subagents"):
        home = self.projects / folder
        home.mkdir(parents=True, exist_ok=True)
        path = home / f"agent-{name}.jsonl"
        path.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        meta = {"description": name, **({"parentAgentId": parent} if parent else {})}
        (home / f"agent-{name}.meta.json").write_text(json.dumps(meta))
        return path

    def rows(self, *tasks):
        return tm.usage_rows(tm.agent_entries(self.projects, self.run_dir, [str(task) for task in tasks or (1,)]))


class AgentEntriesTest(MetricsCase):
    def test_a_repeated_message_counts_once(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(5, "m1", (1, 10, 100, 7)),
                   reply(6, "m1", (1, 10, 100, 7)), tool_result(8), reply(9, "m2", (2, 20, 200, 8)))
        self.assertEqual(self.rows(), [{"role": "build", "model": "claude-sonnet-5", "agents": 1, "active_s": 9,
                                        "input": 3, "cache_write": 30, "cache_read": 300, "output": 15}])

    def test_the_wait_between_two_turns_is_not_active_time(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(10, "m1", (1, 0, 0, 1)),
                   prompt(100, "Fix finding F1"), reply(105, "m2", (1, 0, 0, 1)))
        [row] = self.rows()
        self.assertEqual((row["agents"], row["active_s"], row["output"]), (1, 15, 2))

    def test_nested_agents_count_in_the_role_of_their_parent(self):
        self.agent("r", prompt(0, self.review_prompt(1)), reply(10, "m1", (1, 0, 0, 1), "claude-opus-5"))
        self.agent("c", prompt(5, "/code-review high"), reply(20, "m2", (1, 0, 0, 10), "claude-opus-5"), parent="r")
        self.agent("g", prompt(8, "Check one finding"), reply(12, "m3", (1, 0, 0, 100), "claude-haiku-5"),
                   parent="c", folder="p/s/subagents/workflows/wf_1")
        self.assertEqual([(row["role"], row["model"], row["agents"], row["active_s"], row["output"])
                          for row in self.rows()],
                         [("review", "claude-haiku-5", 1, 4, 100), ("review", "claude-opus-5", 2, 20, 11)])

    def test_only_agents_of_this_task_in_this_plan_count(self):
        self.agent("other-task", prompt(0, self.build_prompt(11)), reply(1, "m1", (1, 0, 0, 1)))
        self.agent("other-plan", prompt(0, self.build_prompt(1, run="alpha-two")), reply(1, "m2", (1, 0, 0, 1)))
        self.agent("dotted-plan", prompt(0, self.build_prompt(1, run="alpha.v2")), reply(1, "m3", (1, 0, 0, 1)))
        self.agent("branch-review", prompt(0, self.review_prompt(1, 2)), reply(1, "m4", (1, 0, 0, 1)))
        self.assertEqual(self.rows(), [])

    def test_a_task_id_can_hold_letters_and_dots(self):
        self.agent("a", prompt(0, self.build_prompt("4b")), reply(4, "m1", (1, 0, 0, 6)))
        self.agent("b", prompt(0, self.build_prompt("9.1")), reply(4, "m2", (1, 0, 0, 7)))
        self.assertEqual([row["output"] for task in ("4b", "9.1", "4", "9") for row in self.rows(task)], [6, 7])

    def test_every_form_of_a_review_diff_name_marks_a_reviewer(self):
        for index, name in enumerate(("review-task1.diff", "review-1a2b3c4..*.diff")):
            self.agent(f"r{index}", prompt(0, self.build_prompt(1) + " and " + name), reply(1, f"m{index}", (1, 0, 0, 1)))
        self.assertEqual([(row["role"], row["agents"]) for row in self.rows()], [("review", 2)])

    def test_an_agent_counts_by_its_own_prompt_when_its_parent_is_not_of_the_task(self):
        self.agent("runner", prompt(0, "Run the plan"), reply(9, "m1", (1, 0, 0, 50)))
        self.agent("a", prompt(1, self.build_prompt(1)), reply(4, "m2", (1, 0, 0, 6)), parent="runner")
        self.assertEqual([(row["role"], row["output"]) for row in self.rows()], [("build", 6)])

    def test_an_agent_split_over_two_sessions_counts_once_with_all_its_tokens(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(4, "m1", (1, 0, 0, 6)))
        self.agent("a", prompt(50, self.build_prompt(1)), reply(52, "m2", (1, 0, 0, 7)), folder="p/s2/subagents")
        [row] = self.rows()
        self.assertEqual((row["agents"], row["active_s"], row["output"]), (1, 6, 13))

    def test_a_batch_implementer_counts_for_exactly_its_batch(self):
        self.agent("a", prompt(0, self.build_prompt(1, 2)), reply(4, "m1", (1, 0, 0, 6)))
        self.assertEqual([row["output"] for row in self.rows(1, 2)], [6])
        self.assertEqual(self.rows(1), [])

    def test_a_line_cut_inside_a_character_is_skipped(self):
        path = self.agent("a", prompt(0, self.build_prompt(1)), reply(4, "m1", (1, 0, 0, 6)))
        with path.open("ab") as handle:
            handle.write(b'{"type": "assist\xe2\x80')
        self.assertEqual([row["output"] for row in self.rows()], [6])

    def test_an_error_message_of_claude_code_gets_no_row(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(4, "m1", (1, 0, 0, 6)),
                   reply(5, "m2", (0, 0, 0, 0), "<synthetic>"))
        self.assertEqual([row["model"] for row in self.rows()], ["claude-sonnet-5"])

    def test_a_hook_line_before_the_prompt_is_skipped(self):
        self.agent("a", {"type": "attachment"}, prompt(0, self.build_prompt(1)), reply(4, "m1", (1, 0, 0, 6)))
        self.assertEqual([row["output"] for row in self.rows()], [6])

    def test_an_unrelated_transcript_is_read_only_up_to_its_prompt(self):
        self.agent("other", prompt(0, "Another job"), *(reply(1, f"m{index}", (1, 0, 0, 1)) for index in range(500)))
        with mock.patch.object(tm.json, "loads", wraps=json.loads) as loads:
            self.assertEqual(self.rows(), [])
        self.assertLess(loads.call_count, 10)

    def test_a_missing_projects_folder_gives_no_rows(self):
        self.assertEqual(self.rows(), [])


class CommandTest(MetricsCase):
    def setUp(self):
        super().setUp()
        self.out = self.run_dir.parent.parent / "metrics" / "run-plan-tasks.jsonl"
        self.ledger("Task 1: dispatched (BASE abc)")
        patcher = mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(self.config)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def ledger(self, *lines):
        (self.run_dir / "progress.md").write_text("\n".join(("# SDD ledger — plan: p.md", "", *lines)) + "\n")

    def opencode_usage(self, *lines):
        base = {"task": "1", "session": "ses_1", "model": "opencode-go/deepseek-v4.1-flash#high", "exit": 0,
                "input": 1000, "cache_write": 0, "cache_read": 500, "output": 40}
        (self.run_dir / "opencode").mkdir(exist_ok=True)
        (self.run_dir / "opencode" / "usage.jsonl").write_text(
            "".join(json.dumps({**base, **line}) + "\n" for line in lines))

    def run_main(self, task="1", lane="code"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = tm.main(["--run-dir", str(self.run_dir), "--task", task, "--lane", lane, "--out", str(self.out)])
        return code, out.getvalue(), err.getvalue()

    def records(self):
        return [json.loads(line) for line in self.out.read_text().splitlines()]

    def test_a_code_task_leaves_one_record_and_prints_its_short_form(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(134, "m1", (26, 102376, 1019795, 9118)))
        self.agent("r", prompt(150, self.review_prompt(1)), reply(336, "m2", (36, 247206, 1453625, 28366), "claude-opus-5"))
        self.ledger("Task 1: dispatched (BASE abc)", "- Task 1: fix round 1/2 (1 addressed, 0 open; commits a..b)",
                    "Task 11: fix round 2/2 (1 addressed, 0 open; commits a..b)")
        code, out, _ = self.run_main()
        self.assertEqual((code, out), (0, " — build sonnet-5 2m14s 1.1M in 9.1k out; "
                                          "review opus-5 3m6s 1.7M in 28.4k out; fixes 1; wall 5m36s\n"))
        [record] = self.records()
        self.assertEqual([row.pop("role") for row in record.pop("usage")], ["build", "review"])
        self.assertEqual(record, {"plan": "alpha", "tasks": ["1"], "lane": "code", "fix_rounds": 1,
                                  "opencode_attempts": 0, "fallback": False, "wall_s": 336, "incomplete": []})

    def test_opencode_runs_join_the_record_as_one_agent_per_session(self):
        self.agent("r", prompt(0, self.review_prompt(1)), reply(5, "m1", (1, 0, 0, 1), "claude-opus-5"))
        self.ledger("Task 1: opencode attempt 1 started (BASE abc)", "OpenCode pid: 11 (task 1)",
                    "OpenCode session: ses_1 (task 1)", "OpenCode pid ended: 11", "OpenCode pid: 12 (task 1)",
                    "Task 1: opencode attempt 1 fix round (1 addressed, 0 open)", "OpenCode pid: 13 (task 2)")
        self.opencode_usage({"start": 100.0, "end": 130.0}, {"start": 200.0, "end": 215.0},
                            {"task": "2", "session": "ses_2", "start": 0.0, "end": 900.0})
        self.assertEqual(self.run_main()[0], 0)
        [record] = self.records()
        self.assertEqual(record["usage"][0], {"role": "build", "model": "opencode-go/deepseek-v4.1-flash#high",
                                              "agents": 1, "active_s": 45, "input": 2000, "cache_write": 0,
                                              "cache_read": 1000, "output": 80})
        self.assertEqual((record["opencode_attempts"], record["fix_rounds"], record["incomplete"]), (1, 1, []))

    def test_missing_usage_is_named_and_never_hidden(self):
        self.assertEqual(self.run_main()[:2],
                         (0, " — fixes 0; wall 0s; metrics incomplete: build, review\n"))
        self.agent("a", prompt(0, self.build_prompt(1)), reply(5, "m1", (1, 0, 0, 1)))
        self.assertEqual(self.run_main(lane="design-doc")[1], " — build sonnet-5 5s 1 in 1 out; fixes 0; wall 5s\n")
        self.ledger("Task 1: opencode attempt 1 started (BASE abc)", "OpenCode pid: 11 (task 1)",
                    "Task 1: fallback to sonnet — attempt lost")
        self.run_main(lane="design-doc")
        self.assertEqual([record["incomplete"] for record in self.records()], [["build", "review"], [], ["opencode"]])
        self.assertTrue(self.records()[-1]["fallback"])

    def test_a_refused_opencode_run_is_not_missing_usage(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(5, "m1", (1, 0, 0, 1)))
        self.ledger("Task 1: opencode attempt 1 started (BASE abc)", "Task 1: fallback to sonnet — repo not allowed")
        self.run_main(lane="design-doc")
        self.assertEqual(self.records()[0]["incomplete"], [])

    def test_a_fallback_without_its_sonnet_transcript_is_missing_a_build(self):
        self.ledger("OpenCode pid: 11 (task 1)", "Task 1: fallback to sonnet — two attempts failed")
        self.opencode_usage({"start": 100.0, "end": 130.0})
        self.run_main(lane="design-doc")
        self.assertEqual(self.records()[0]["incomplete"], ["build"])

    def test_a_batch_leaves_one_record_with_every_task(self):
        self.agent("a", prompt(0, self.build_prompt(1, 2)), reply(5, "m1", (1, 0, 0, 1)))
        self.run_main(task="1,2", lane="design-doc")
        self.assertEqual([(record["tasks"], record["incomplete"]) for record in self.records()], [(["1", "2"], [])])

    def test_check_rounds_and_fix_rounds_both_count(self):
        check = "Task 1: check round {}/2 (unproven; commits a{}..b{})"
        fix = "Task 1: fix round {}/2 (1 addressed, 0 open; commits c{}..d{})"
        first, second = check.format(1, 1, 1), check.format(2, 2, 2)
        fix_one, fix_two = fix.format(1, 1, 1), fix.format(2, 2, 2)
        attempts = ["Task 1: opencode attempt 1 started (BASE a)", first,
                    "Task 1: opencode attempt 2 started (BASE a)", check.format(1, 3, 3)]
        cases = (([first], 1), ([first, second], 2), ([fix_one, second], 2), ([first, fix_two], 2),
                 ([first, first], 1), (["Task 1: fix round 2 dispatched (FIX_BASE b1)", second], 2),
                 (["Task 1: fix round 1/2 dispatched (FIX_BASE b1)", fix_one], 1), (attempts, 2),
                 (attempts + ["Task 1: fallback to sonnet — two attempts failed", fix_one], 3),
                 (["Task 1: red check failed: unproven at b1 (1 red, 0 born green)"], 0))
        for lines, expected in cases:
            with self.subTest(lines=lines):
                self.ledger(*lines)
                self.run_main()
                self.assertEqual(self.records()[-1]["fix_rounds"], expected)

    def test_git_ignores_the_metrics_folder(self):
        subprocess.run(["git", "init", "-q", str(self.run_dir.parent.parent)], check=True)
        self.run_main()
        self.run_main()
        listed = subprocess.run(["git", "-C", str(self.run_dir.parent.parent), "status", "--porcelain", "-uall"],
                                check=True, capture_output=True, text=True).stdout
        self.assertNotIn("metrics/", listed)
        self.assertEqual(len(self.records()), 2)

    def test_an_unwritable_output_file_prints_no_short_form(self):
        self.out.mkdir(parents=True)
        code, out, err = self.run_main()
        self.assertEqual((code, out), (1, ""))
        self.assertIn("run-plan-tasks.jsonl", err)


class SkillCommandTest(MetricsCase):
    LINE = "Task {}: complete (commits 1a2b3c4..5d6e7f8, review clean)"

    def setUp(self):
        super().setUp()
        (self.run_dir / "progress.md").write_text("# SDD ledger\n")
        self.runtime = self.run_dir.parent.parent

    def complete(self, *tasks):
        text = (SCRIPT.parents[1] / "SKILL.md").read_text()
        [call] = [line for line in text.splitlines() if line.startswith("metrics=")]
        [write] = [line for line in text.splitlines() if line.startswith("printf ")]
        command = "\n".join([call, *(write.replace("<completion line>", self.LINE.format(task)) for task in tasks)])
        for name, value in (("<abs>", SCRIPT.parents[1]), ("<N>", ",".join(map(str, tasks))),
                            ("<workspace>", self.run_dir), ("<runtime>", self.runtime), ("<lane>", "design-doc")):
            command = command.replace(name, str(value))
        subprocess.run(["/bin/sh", "-c", command], env={**os.environ, "CLAUDE_CONFIG_DIR": str(self.config)},
                       stderr=subprocess.DEVNULL, check=True)
        return [line for line in (self.run_dir / "progress.md").read_text().splitlines()[1:] if line]

    def test_the_command_in_the_skill_ends_the_completion_line(self):
        self.agent("a", prompt(0, self.build_prompt(1)), reply(5, "m1", (1, 0, 0, 1)))
        self.assertEqual(self.complete(1),
                         [self.LINE.format(1) + " — build sonnet-5 5s 1 in 1 out; fixes 0; wall 5s"])

    def test_a_batch_writes_one_line_per_task_and_one_record(self):
        self.agent("a", prompt(0, self.build_prompt(3, 4)), reply(5, "m1", (1, 0, 0, 1)))
        end = " — build sonnet-5 5s 1 in 1 out; fixes 0; wall 5s"
        self.assertEqual(self.complete(3, 4), [self.LINE.format(3) + end, self.LINE.format(4) + end])
        self.assertEqual(len((self.runtime / "metrics" / "run-plan-tasks.jsonl").read_text().splitlines()), 1)

    def test_a_ledger_without_a_final_newline_keeps_its_last_line_apart(self):
        (self.run_dir / "progress.md").write_text("# SDD ledger\nTask 1: dispatched (BASE abc)")
        self.assertEqual(self.complete(1)[0], "Task 1: dispatched (BASE abc)")
        self.assertTrue(self.complete(1)[1].startswith(self.LINE.format(1)))

    def test_the_completion_line_goes_in_when_the_script_fails(self):
        (self.runtime / "metrics" / "run-plan-tasks.jsonl").mkdir(parents=True)
        self.assertEqual(self.complete(1), [self.LINE.format(1)])


if __name__ == "__main__":
    unittest.main()
