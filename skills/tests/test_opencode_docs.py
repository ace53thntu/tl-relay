import pathlib, unittest

SKILLS = pathlib.Path(__file__).resolve().parents[1]


class OpenCodePromptTest(unittest.TestCase):
    def setUp(self):
        self.text = (SKILLS / "run-plan/opencode-prompt.md").read_text()

    def test_has_every_placeholder(self):
        for ph in ("[TASK]", "[BRIEF_FILE]", "[REPORT_FILE]", "[DIRECTORY]", "[CONTEXT]"):
            self.assertIn(ph, self.text)

    def test_drops_agent_header_and_spawn_rules(self):
        for gone in ("Agent call", "subagent_type", "model:", "## Work alone"):
            self.assertNotIn(gone, self.text)

    def test_keeps_report_and_reply_contract(self):
        for kept in ("**Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT", "TDD Evidence", "## Fix rounds"):
            self.assertIn(kept, self.text)

    def test_one_shot_questions_become_needs_context(self):
        self.assertIn("NEEDS_CONTEXT", self.text)
        self.assertNotIn("Ask before the first edit", self.text)
