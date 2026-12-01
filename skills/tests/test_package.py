import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _workflow():
    return (ROOT / ".github/workflows/test.yml").read_text()


def _edit_job(text, job, old, new):
    head, sep, tail = text.partition("\n  %s:\n" % job)
    nxt = re.search(r"\n  [A-Za-z0-9_-]+:\n", tail)
    end = nxt.start() if nxt else len(tail)
    return head + sep + tail[:end].replace(old, new) + tail[end:]


CI_JOBS = ("suites", "python-versions")
CI_SUITE_NEEDLES = ("skills/tests", "maintainer/runtime/tests", "maintainer/hooks/tests/run.sh",
                    "skills/$s/scripts", "maintainer/skills/retro/scripts",
                    "skills/technical-writing/vale/test.sh", "cp maintainer/ci/stub-claude",
                    '-z "${CLAUDE_STUB_LOG:-}"')
CI_EXEMPT = {
    "python-versions": ("maintainer/hooks/tests/run.sh", "skills/technical-writing/vale/test.sh"),
}


def ci_jobs(text):
    body = text.split("\njobs:\n", 1)[1] if "\njobs:\n" in text else ""
    jobs = {}
    name = None
    for line in body.splitlines(keepends=True):
        m = re.match(r"^  ([A-Za-z0-9_-]+):$", line.rstrip("\n"))
        if m:
            name = m.group(1)
            jobs[name] = ""
        elif name is not None:
            jobs[name] += line
    return jobs


def ci_run_text(body):
    lines = []
    block = None
    for line in body.splitlines():
        if block is not None and (not line.strip() or len(line) - len(line.lstrip()) > block):
            lines.append(line)
            continue
        block = None
        m = re.match(r"^( *(?:- )?)run: *(.*)$", line)
        if m and m.group(2).startswith(("|", ">")):
            block = len(m.group(1))
        elif m:
            lines.append(m.group(2))
    return "\n".join(re.sub(r"(^|\s)#.*", "", line) for line in lines)


def ci_needle_problems(text):
    jobs = ci_jobs(text)
    problems = []
    if tuple(jobs) != CI_JOBS:
        problems.append("jobs are " + ", ".join(jobs))
    for job in CI_EXEMPT:
        if job not in jobs:
            problems.append("exemption names a missing job: %s" % job)
    for job, body in jobs.items():
        commands = ci_run_text(body)
        for needle in CI_SUITE_NEEDLES:
            if needle not in commands and needle not in CI_EXEMPT.get(job, ()):
                problems.append("%s lacks %s" % (job, needle))
    return problems


class PackageTest(unittest.TestCase):
    def test_plugin_manifest(self):
        m = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
        self.assertEqual((m["name"], m["version"], m["license"]), ("tl-relay", "0.3.11", "MIT"))

    def test_marketplace_version_matches_the_plugin(self):
        plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text())
        market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        self.assertEqual([p.get("version") for p in market["plugins"]], [plugin["version"]])

    def bundles(self):
        section = (ROOT / "README.md").read_text().split("### Bundles", 1)[1].split("\n### ", 1)[0]
        rows = {m.group(1): set(re.findall(r"`([a-z-]+)`", m.group(2)))
                for m in re.finditer(r"^\| (\w+) \| (`.*) \|$", section, re.M)}
        commands = [set(re.findall(r"--skill ([a-z-]+)", block))
                    for block in re.findall(r"```sh\n(.*?)```", section, re.S)]
        return rows, commands

    def test_each_readme_bundle_has_a_matching_install_command(self):
        rows, commands = self.bundles()
        self.assertEqual(set(rows), {"Design", "Build"})
        for name, skills in rows.items():
            self.assertIn(skills, commands, name)

    def test_build_bundle_carries_the_run_plan_sub_skills(self):
        rows, _ = self.bundles()
        required = re.findall(r"the `([a-z-]+)` skill\. \*\*REQUIRED SUB-SKILL", (ROOT / "skills/run-plan/SKILL.md").read_text())
        self.assertTrue(required)
        self.assertLessEqual(set(required), rows["Build"])

    def test_each_bundle_carries_the_skills_its_members_read_code_through(self):
        rows, _ = self.bundles()
        for name, skills in rows.items():
            for member in skills:
                text = (ROOT / "skills" / member / "SKILL.md").read_text()
                needed = set(re.findall(r"[Rr]ead the code through `([a-z-]+)`", text))
                self.assertLessEqual(needed, skills, "%s bundle, %s" % (name, member))

    def test_readme_says_npx_installs_the_main_branch_and_how_to_pin(self):
        text = (ROOT / "README.md").read_text()
        self.assertIn("installs the skills from the `main` branch", text)
        self.assertIn("npx skills add ace53thntu/tl-relay@v", text)

    def test_readme_says_npx_without_agent_also_writes_claude_skills(self):
        self.assertIn("`.claude/skills/`", (ROOT / "README.md").read_text())

    def test_readme_requirements_name_the_supported_systems(self):
        section = (ROOT / "README.md").read_text().split("### Requirements", 1)[1].split("\n### ", 1)[0]
        self.assertIn("- macOS or Linux.", section)

    def test_readme_allows_the_plugin_cache(self):
        section = (ROOT / "README.md").read_text().split("### Claude Code plugin", 1)[1].split("\n### ", 1)[0]
        for needle in ('"additionalDirectories": ["~/.claude/plugins/cache/tl-relay"]',
                       '"Bash(python3 /*/.claude/plugins/cache/tl-relay/*)"',
                       '"Bash(python3 \\"/*/.claude/plugins/cache/tl-relay/*)"',
                       '"Bash(sh /*/.claude/plugins/cache/tl-relay/*)"',
                       '"Bash(/*/.claude/plugins/cache/tl-relay/*/.venv/bin/python /*/.claude/plugins/cache/tl-relay/*)"',
                       '"Bash(\\"/*/.claude/plugins/cache/tl-relay/*/.venv/bin/python\\" \\"/*/.claude/plugins/cache/tl-relay/*)"'):
            self.assertIn(needle, section)
        self.assertNotIn("Bash(python3 */", section)
        self.assertNotIn("Bash(sh */", section)

    def test_marketplace_points_at_the_root(self):
        m = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text())
        self.assertEqual(m["name"], "tl-relay")
        self.assertEqual([(p["name"], p["source"]) for p in m["plugins"]], [("tl-relay", "./")])

    def test_hook_uses_plugin_root(self):
        cmd = json.dumps(json.loads((ROOT / "hooks/hooks.json").read_text()))
        self.assertIn("SessionStart", cmd)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/hooks/session-start-skills.sh", cmd)

    @unittest.skipUnless(os.access("/usr/bin/jq", os.X_OK) or shutil.which("jq"), "jq missing")
    def test_hook_prints_using_tl_relay_from_plugin_root(self):
        env = {k: v for k, v in os.environ.items() if k != "TL_RELAY_BOOTSTRAP_SKILL"}
        env["CLAUDE_PLUGIN_ROOT"] = str(ROOT)
        out = subprocess.run(["sh", str(ROOT / "hooks/session-start-skills.sh")], input=b"{}", env=env,
                             stdout=subprocess.PIPE, check=True).stdout.decode()
        context = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("name: using-tl-relay", context)

    def test_config_example_lists_every_key(self):
        text = (ROOT / "config.example.yaml").read_text()
        for key in ("knowledge_dir", "state_dir", "worktree_dir", "operator_language", "publish:", "command", "confirm_flag", "keep",
                    "tracker:", "comment", "vale:", "vocab", "{dir}", "{target}", "{body_file}"):
            self.assertIn(key, text)

    def test_public_tree_is_free_of_home_couplings(self):
        skip = {"__pycache__", ".venv", "tests"}
        suffixes = (".md", ".py", ".sh", ".js", ".json", ".yaml", ".yml")
        for top in ("skills", "agents", "hooks", "README.md", "config.example.yaml", ".claude-plugin"):
            for path in [ROOT / top] if (ROOT / top).is_file() else (ROOT / top).rglob("*"):
                rel = path.relative_to(ROOT).parts
                if not path.is_file() or skip & set(rel):
                    continue
                in_scripts = rel[0] == "skills" and "scripts" in rel
                if path.suffix not in suffixes and not (in_scripts and path.suffix == ""):
                    continue
                try:
                    text = path.read_text()
                except UnicodeDecodeError:
                    continue
                for needle in ("AI_SDLC_HOME", "ai-sdlc.yaml", "~/.claude/skills", ".ai-sdlc/", "ai-sdlc"):
                    self.assertNotIn(needle, text, "%s: %s" % (path, needle))

    def test_gitignore_covers_state(self):
        text = (ROOT / ".gitignore").read_text()
        self.assertIn(".tl-relay/sdd/", text)
        self.assertIn(".tl-relay/designs/", text)

    def test_ci_runs_every_suite_with_a_stub_claude(self):
        text = _workflow()
        for needle in ("pull_request", "push"):
            self.assertIn(needle, text)
        blocks = re.findall(r"^( *)env:\n((?:\1 +.*\n)+)", text, re.M)
        for _, body in blocks:
            self.assertNotIn("runner.", body)
        self.assertEqual(ci_needle_problems(text), [])

    def test_ci_needles_catch_a_step_dropped_from_one_job(self):
        text = _edit_job(_workflow(), "suites", "maintainer/runtime/tests", "maintainer/runtime/gone")
        self.assertEqual(ci_needle_problems(text), ["suites lacks maintainer/runtime/tests"])

    def test_ci_needles_catch_a_stub_step_dropped_from_one_job(self):
        text = _edit_job(_workflow(), "python-versions", "cp maintainer/ci/stub-claude", "true")
        self.assertEqual(ci_needle_problems(text), ["python-versions lacks cp maintainer/ci/stub-claude"])

    def test_ci_needles_catch_a_dropped_one_line_run_under_a_kept_step_name(self):
        text = _edit_job(_workflow(), "suites", '"$GITHUB_WORKSPACE/skills/tests"', '"$GITHUB_WORKSPACE/gone"')
        self.assertIn("- name: skills/tests", ci_jobs(text)["suites"])
        self.assertEqual(ci_needle_problems(text), ["suites lacks skills/tests"])

    def test_ci_needles_catch_a_dropped_block_run_under_a_kept_step_name(self):
        text = _edit_job(_workflow(), "python-versions", '"$GITHUB_WORKSPACE/maintainer/runtime/tests"',
                         '"$GITHUB_WORKSPACE/gone"')
        self.assertIn("- name: maintainer/runtime/tests", ci_jobs(text)["python-versions"])
        self.assertEqual(ci_needle_problems(text), ["python-versions lacks maintainer/runtime/tests"])

    def test_ci_needles_skip_a_commented_out_run_line(self):
        line = 'python -m unittest discover -s "$GITHUB_WORKSPACE/maintainer/skills/retro/scripts"'
        text = _edit_job(_workflow(), "python-versions", line, "# " + line)
        self.assertEqual(ci_needle_problems(text), ["python-versions lacks maintainer/skills/retro/scripts"])

    def test_ci_needles_skip_a_trailing_comment(self):
        line = "sh skills/technical-writing/vale/test.sh"
        text = _edit_job(_workflow(), "suites", line, "true # " + line)
        self.assertEqual(ci_needle_problems(text), ["suites lacks skills/technical-writing/vale/test.sh"])

    def test_ci_needles_end_a_block_at_the_next_key_of_its_step(self):
        step = "      - name: Vale gate\n        if: ${{ !cancelled() }}\n        run: sh skills/technical-writing/vale/test.sh"
        text = _edit_job(_workflow(), "suites", step,
                         "      - run: |\n          true\n        name: skills/technical-writing/vale/test.sh")
        self.assertEqual(ci_needle_problems(text), ["suites lacks skills/technical-writing/vale/test.sh"])

    def test_ci_needles_read_a_run_key_that_opens_its_step(self):
        step = "      - name: Vale gate\n        if: ${{ !cancelled() }}\n        run: sh"
        text = _edit_job(_workflow(), "suites", step, "      - run: sh")
        self.assertNotIn("Vale gate", text)
        self.assertEqual(ci_needle_problems(text), [])

    def test_ci_needles_hold_a_new_job_to_every_suite(self):
        text = _workflow() + "\n  lint:\n    runs-on: ubuntu-24.04\n    steps:\n      - run: true\n"
        problems = ci_needle_problems(text)
        self.assertEqual(problems[0], "jobs are suites, python-versions, lint")
        self.assertIn("lint lacks skills/tests", problems)
        self.assertIn("lint lacks skills/technical-writing/vale/test.sh", problems)

    def test_ci_needles_catch_a_stale_exemption(self):
        text = _workflow().replace("\n  python-versions:\n", "\n  versions:\n")
        problems = ci_needle_problems(text)
        self.assertIn("exemption names a missing job: python-versions", problems)
        self.assertIn("versions lacks skills/technical-writing/vale/test.sh", problems)


if __name__ == "__main__":
    unittest.main()
