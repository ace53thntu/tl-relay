import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "skills" / "tl-design" / "workflows" / "design-set-write.js"
HARNESS = Path(__file__).resolve().parent / "workflow_harness.mjs"


@unittest.skipUnless(shutil.which("node"), "node not on PATH")
class DesignSetWriteTest(unittest.TestCase):
    def prompts(self, phase, **extra):
        args = {"phase": phase, "handle": "demo", "knowledge": "/k", "skills": "/s", "ledger": "/l.md",
                "modules": ["orders", "stock"], **extra}
        done = subprocess.run(["node", str(HARNESS), str(SCRIPT), json.dumps(args)], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        calls = [json.loads(line) for line in done.stdout.splitlines()]
        return {c["opts"]["label"]: c["prompt"] for c in calls}

    def test_one_writer_creates_the_lld_container(self):
        prompts = self.prompts("write")
        container = "/k/designs/demo/lld/index.md"
        self.assertIn(f"Write {container}", prompts["write orders"])
        self.assertIn("orders, stock", prompts["write orders"])
        self.assertIn(f"and {container}.", prompts["write orders"])
        self.assertNotIn(container, prompts["write stock"])

    def test_every_writer_opens_module_page_titles_with_the_set_title(self):
        for label, prompt in self.prompts("write").items():
            self.assertIn("each opens with the set title", prompt, label)
            self.assertIn("`API 4.N: <METHOD path> - <summary>`", prompt, label)

    def test_only_the_container_owner_may_fix_it(self):
        findings = [{"id": f"{m}-1", "category": "SKILL", "module": m, "file": "x.md", "summary": "s"}
                    for m in ("orders", "stock")]
        prompts = self.prompts("fix", findings=findings)
        self.assertIn("/k/designs/demo/lld/index.md", prompts["fix orders"])
        self.assertNotIn("/k/designs/demo/lld/index.md", prompts["fix stock"])

    def test_review_covers_the_container_and_the_titles(self):
        prompt = self.prompts("review")["review set"]
        self.assertIn("/k/designs/demo/lld/index.md", prompt)
        self.assertIn("opens with the set title", prompt)


if __name__ == "__main__":
    unittest.main()
