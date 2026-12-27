from __future__ import annotations

import importlib.util
import json
import pathlib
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


if __name__ == "__main__":
    unittest.main()
