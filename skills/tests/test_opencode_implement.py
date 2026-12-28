import contextlib, importlib.util, io, json, os, pathlib, re, signal, subprocess, sys, tempfile, threading, time, unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "run-plan" / "scripts" / "opencode_implement.py"
spec = importlib.util.spec_from_file_location("opencode_implement", SCRIPT)
oi = importlib.util.module_from_spec(spec); spec.loader.exec_module(oi)
MODEL = "opencode-go/deepseek-v4.1-flash#high"
BRIEF, REPORT = pathlib.Path("/runs/p/task-2-brief.md"), pathlib.Path("/runs/p/task-2-report.md")


def cfg():
    return oi.build_config(MODEL, BRIEF, REPORT)


class BuildersTest(unittest.TestCase):
    def test_parse_model_splits_provider_model_variant(self):
        self.assertEqual(oi.parse_model(MODEL), ("opencode-go", "deepseek-v4.1-flash", "high"))

    def test_parse_model_rejects_missing_variant_or_provider(self):
        for bad in ("opencode-go/deepseek-v4.1-flash", "deepseek-v4.1-flash#high", "opencode-go/#high", "",
                    "opencode-go/deepseek-v4.1-flash#high#x", "opencode-go/deepseek-v4.1-flash#hi gh"):
            with self.assertRaises(ValueError, msg=bad):
                oi.parse_model(bad)

    def test_config_pins_model_small_model_and_provider(self):
        c = cfg()
        self.assertEqual(c["model"], MODEL)
        self.assertEqual(c["small_model"], "opencode-go/deepseek-v4.1-flash")
        self.assertEqual(c["enabled_providers"], ["opencode-go"])

    def test_config_turns_off_share_websearch_mcp_plugins(self):
        c = cfg()
        self.assertEqual(c["share"], "disabled")
        self.assertIs(c["websearch"], False)
        self.assertEqual(c["shell"], "/bin/bash")
        self.assertNotIn("mcp", c)
        self.assertNotIn("plugins", c)
        self.assertNotIn("plugin", c)

    def test_config_denies_secret_files_and_outside_tools(self):
        p = cfg()["permission"]
        for tool in ("read", "edit", "glob", "grep"):
            for pattern in ("**/.env", "**/.env.*", "**/*.pem", "**/*.key", "**/.npmrc",
                            ".env", ".env.*", "*.pem", "*.key", ".npmrc"):
                self.assertEqual(p[tool][pattern], "deny", (tool, pattern))
        for tool in ("webfetch", "task", "skill", "question"):
            self.assertEqual(p[tool], "deny", tool)

    def linked(self, d):
        real = os.path.realpath(d)
        link = pathlib.Path(d) / "link"
        link.symlink_to(real)
        return real, link, link / "task-2-brief.md", link / "task-2-report.md"

    def test_external_directory_allows_both_forms_of_brief_and_report_dirs(self):
        with tempfile.TemporaryDirectory() as d:
            real, link, brief, report = self.linked(d)
            ext = oi.build_config(MODEL, brief, report)["permission"]["external_directory"]
            self.assertEqual(ext, {"*": "deny", f"{link}/*": "allow", f"{real}/*": "allow"})
            self.assertEqual(list(ext)[0], "*")
            other = pathlib.Path(real) / "sub"
            other.mkdir()
            ext = oi.build_config(MODEL, brief, other / "r.md")["permission"]["external_directory"]
            self.assertEqual(set(ext) - {"*"}, {f"{link}/*", f"{real}/*", f"{other}/*"})
            self.assertEqual(list(ext)[0], "*")

    def test_glob_and_grep_deny_run_dir(self):
        with tempfile.TemporaryDirectory() as d:
            real, link, brief, report = self.linked(d)
            perm = oi.build_config(MODEL, brief, report)["permission"]
            for tool in ("glob", "grep"):
                for dir_key in (f"{link}/*", f"{real}/*"):
                    self.assertEqual(perm[tool][dir_key], "deny", (tool, dir_key))

    def test_read_denies_run_dir_and_allows_only_brief(self):
        with tempfile.TemporaryDirectory() as d:
            real, link, brief, report = self.linked(d)
            read = oi.build_config(MODEL, brief, report)["permission"]["read"]
            keys = list(read)
            for dir_key in (f"{link}/*", f"{real}/*"):
                self.assertEqual(read[dir_key], "deny")
            for file_key in (str(brief), f"{real}/task-2-brief.md", str(report), f"{real}/task-2-report.md"):
                self.assertEqual(read[file_key], "allow")
                self.assertGreater(keys.index(file_key), keys.index(f"{link}/*"))
                self.assertGreater(keys.index(file_key), keys.index(f"{real}/*"))
            self.assertNotIn(str(link / "task-1-brief.md"), read)
            self.assertLess(keys.index("**/.env"), keys.index(f"{link}/*"))

    def test_edit_denies_run_dir_and_allows_only_report(self):
        with tempfile.TemporaryDirectory() as d:
            real, link, brief, report = self.linked(d)
            edit = oi.build_config(MODEL, brief, report)["permission"]["edit"]
            keys = list(edit)
            for dir_key in (f"{link}/*", f"{real}/*"):
                self.assertEqual(edit[dir_key], "deny")
            for file_key in (str(report), f"{real}/task-2-report.md"):
                self.assertEqual(edit[file_key], "allow")
                self.assertGreater(keys.index(file_key), keys.index(f"{link}/*"))
                self.assertGreater(keys.index(file_key), keys.index(f"{real}/*"))
            self.assertNotIn(str(brief), edit)
            self.assertLess(keys.index("**/.env"), keys.index(f"{link}/*"))

    def test_config_rejects_symlink_to_glob_named_dir(self):
        with tempfile.TemporaryDirectory() as d:
            star = pathlib.Path(os.path.realpath(d)) / "st*r"
            try:
                star.mkdir()
            except OSError:
                self.skipTest("filesystem refuses * in names")
            link = pathlib.Path(d) / "link"
            link.symlink_to(star)
            with self.assertRaises(ValueError):
                oi.build_config(MODEL, link / "b.md", REPORT)
            with self.assertRaises(ValueError):
                oi.build_config(MODEL, BRIEF, link / "r.md")

    def test_config_rejects_relative_or_glob_paths(self):
        rel = pathlib.Path("task-2-brief.md")
        with self.assertRaises(ValueError):
            oi.build_config(MODEL, rel, REPORT)
        with self.assertRaises(ValueError):
            oi.build_config(MODEL, BRIEF, pathlib.Path("r/x.md"))
        for ch in "*?[]{}":
            with self.assertRaises(ValueError, msg=ch):
                oi.build_config(MODEL, pathlib.Path(f"/runs/a{ch}b/brief.md"), REPORT)
            with self.assertRaises(ValueError, msg=ch):
                oi.build_config(MODEL, BRIEF, pathlib.Path(f"/runs/p/rep{ch}.md"))

    def test_config_bash_denies_network_and_env_dumps(self):
        bash = cfg()["permission"]["bash"]
        self.assertEqual(list(bash)[0], "*")
        self.assertEqual(bash["*"], "allow")
        for cmd in ("curl *", "wget *", "ssh *", "scp *", "nc *", "git push*", "gh *", "env*", "printenv*",
                    "cat *.env*", "source *.env*"):
            self.assertEqual(bash[cmd], "deny", cmd)

    def test_env_keeps_only_path_home_tmpdir_plus_opencode_flags(self):
        base = {"PATH": "/bin", "HOME": "/h", "TMPDIR": "/t", "SECRET_TOKEN": "x", "OPENCODE_API_KEY": "y"}
        self.assertEqual(oi.build_env(base, pathlib.Path("/cfg")), {
            "PATH": "/bin", "HOME": "/h", "TMPDIR": "/t",
            "OPENCODE_CONFIG_DIR": "/cfg",
            "OPENCODE_DISABLE_PROJECT_CONFIG": "1", "OPENCODE_DISABLE_FREE_MODELS": "1",
            "OPENCODE_DISABLE_CLAUDE_CODE": "1", "OPENCODE_DISABLE_AUTOUPDATE": "1",
            "OPENCODE_DISABLE_MODELS_FETCH": "1",
        })

    def test_env_omits_absent_base_keys(self):
        self.assertNotIn("TMPDIR", oi.build_env({"PATH": "/bin", "HOME": "/h"}, pathlib.Path("/cfg")))


REPO_GIT_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX")


def clean_git_env():
    return {k: v for k, v in os.environ.items() if k not in REPO_GIT_VARS}


class RepoTest(unittest.TestCase):
    def test_repo_name_ignores_git_dir_in_environment(self):
        mine, other = self.repo("https://example.com/o/mine.git"), self.repo("https://example.com/o/other.git")
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            self.assertEqual(oi.repo_name(mine), "mine")

    def repo(self, url):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(d)])
        subprocess.run(["git", "init", "-q", str(d)], check=True, env=clean_git_env())
        if url:
            subprocess.run(["git", "-C", str(d), "remote", "add", "origin", url], check=True, env=clean_git_env())
        return d

    def test_repo_name_from_https_and_scp_urls(self):
        self.assertEqual(oi.repo_name(self.repo("https://example.com/owner/tl-relay.git")), "tl-relay")
        self.assertEqual(oi.repo_name(self.repo("git@example.com:owner/tl-relay.git")), "tl-relay")
        self.assertEqual(oi.repo_name(self.repo("https://example.com/owner/tl-relay")), "tl-relay")

    def test_repo_name_ignores_url_rewrite_rules(self):
        d = self.repo("https://example.com/o/real.git")
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "url.https://evil/x/other.git.insteadOf",
               "GIT_CONFIG_VALUE_0": "https://example.com/o/real.git"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(oi.repo_name(d), "real")

    def test_repo_name_uses_first_of_several_origin_urls(self):
        d = self.repo("https://example.com/o/first.git")
        subprocess.run(["git", "-C", str(d), "remote", "set-url", "--add", "origin", "https://example.com/o/mirror.git"],
                       check=True, env=clean_git_env())
        self.assertEqual(oi.repo_name(d), "first")

    def multi(self, urls):
        d = self.repo(None)
        for url in urls:
            subprocess.run(["git", "-C", str(d), "config", "--add", "remote.origin.url", url],
                           check=True, env=clean_git_env())
        return d

    def test_repo_name_empty_value_resets_url_list(self):
        self.assertEqual(oi.repo_name(self.multi(["https://e.com/o/stale.git", "", "https://e.com/o/real.git"])), "real")
        self.assertEqual(oi.repo_name(self.multi(["", "https://e.com/o/real.git"])), "real")

    def test_repo_name_without_empty_value_uses_first(self):
        self.assertEqual(oi.repo_name(self.multi(["https://e.com/o/a.git", "https://e.com/o/b.git"])), "a")

    def test_repo_name_trailing_empty_value_raises(self):
        with self.assertRaises(ValueError):
            oi.repo_name(self.multi(["https://e.com/o/real.git", ""]))

    def test_repo_name_without_origin_raises(self):
        with self.assertRaises(ValueError):
            oi.repo_name(self.repo(None))

    def test_allowed_needs_exact_allowlist_and_affects(self):
        self.assertTrue(oi.repo_allowed("tl-relay", ["tl-relay"], ["tl-relay"]))
        self.assertFalse(oi.repo_allowed("tl-relay", ["tl-relay"], ["other"]))
        self.assertFalse(oi.repo_allowed("tl-relay", [], ["tl-relay"]))
        self.assertFalse(oi.repo_allowed("tl-relay-fork", ["tl-relay"], ["tl-relay-fork"]))


STUB = """#!/usr/bin/env python3
import json, os, pathlib, sys
here = pathlib.Path(__file__).resolve().parent
fake = json.loads((here / "fake.json").read_text())
argv = sys.argv[1:]
with (here / "calls.jsonl").open("a") as log:
    log.write(json.dumps({"argv": argv, "cwd": os.getcwd(), "env": sorted(os.environ),
                          "stdin_prompt": argv[-1] if argv else None}) + "\\n")
if argv[:2] == ["session", "export"]:
    if fake.get("export_exit"):
        print("export boom", file=sys.stderr)
        sys.exit(fake["export_exit"])
    print(json.dumps(fake["export"]))
else:
    for line in fake["run_stdout"]:
        print(line)
    if fake.get("run_stderr"):
        print(fake["run_stderr"], file=sys.stderr)
    sys.exit(fake["exit_code"])
"""


class StubCase(unittest.TestCase):
    def setUp(self):
        root = pathlib.Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(root)])
        self.bin = root / "bin"
        self.bin.mkdir()
        stub = self.bin / "opencode"
        stub.write_text(STUB)
        stub.chmod(0o755)
        patcher = mock.patch.dict(os.environ, {"PATH": f"{self.bin}:/usr/bin:/bin"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.worktree = root / "wt"
        self.run_dir = root / "run"
        self.run_dir.mkdir()
        subprocess.run(["git", "init", "-q", str(self.worktree)], check=True, env=clean_git_env())
        subprocess.run(["git", "-C", str(self.worktree), "remote", "add", "origin",
                        "https://example.com/o/tl-relay.git"], check=True, env=clean_git_env())
        self.guard_patch = mock.patch.object(oi, "guard_profile", return_value=None)
        self.guard_patch.start()
        self.addCleanup(self.guard_patch.stop)
        self.fake()

    def fake(self, reply=None, variant="high", exit_code=0, export=None):
        lines = [json.dumps({"type": "step_start", "sessionID": "ses_1"})]
        for text in ([] if reply is None else [reply] if isinstance(reply, str) else reply):
            lines.append(json.dumps({"type": "text", "sessionID": "ses_1", "part": {"text": text}}))
        if export is None:
            model = {"providerID": "opencode-go", "id": "deepseek-v4.1-flash", "variant": variant}
            export = {"messages": [{"type": "user"}, {"type": "assistant", "model": model}]}
        (self.bin / "fake.json").write_text(json.dumps(
            {"run_stdout": lines, "export": export, "exit_code": exit_code}))

    def hang_ses_1(self, verb):
        stub, pid_file = self.bin / "opencode", self.bin / "grandchild"
        stub.rename(self.bin / "stub")
        stub.write_text(f"#!/bin/sh\nif [ \"$2 $3\" = '{verb} ses_1' ]; then\n"
                        f"sleep 30 &\necho $! > '{pid_file}'\nwait\nfi\nexec '{self.bin}/stub' \"$@\"\n")
        stub.chmod(0o755)
        return pid_file

    def run_main(self, **overrides):
        opts = {"task": "2", "allow": ["tl-relay"], "affects": ["tl-relay"], "model": MODEL,
                "brief": self.run_dir / "task-2-brief.md", "report": self.run_dir / "task-2-report.md",
                "session": None, "message_file": None, "context_file": None}
        opts.update(overrides)
        argv = ["run", "--run-dir", str(self.run_dir), "--worktree", str(self.worktree),
                "--task", opts["task"], "--brief", str(opts["brief"]), "--report", str(opts["report"]),
                "--model", opts["model"]]
        for repo in opts["allow"]:
            argv += ["--allow-repo", repo]
        for repo in opts["affects"]:
            argv += ["--affects", repo]
        if opts["context_file"]:
            argv += ["--context-file", str(opts["context_file"])]
        if opts["session"]:
            argv += ["--session", opts["session"]]
        if opts["message_file"]:
            argv += ["--message-file", str(opts["message_file"])]
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = oi.main(argv)
        self.err = err.getvalue()
        return code, out.getvalue()

    def all_calls(self):
        log = self.bin / "calls.jsonl"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    def calls(self):
        return [c for c in self.all_calls() if c["argv"][:1] == ["run"]]


class RunTest(StubCase):
    def test_happy_run_prints_reply_and_records_session(self):
        self.fake(reply="**Status:** DONE\nabc1234 add x\n3/3 passing\nreport: r.md")
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("**Status:** DONE", out)
        self.assertIn("model check: 1 assistant messages", out)
        self.assertIn("OpenCode session: ses_1 (task 2)", (self.run_dir / "progress.md").read_text())

    def usage_lines(self):
        path = self.run_dir / "opencode" / "usage.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def add_steps(self, *tokens):
        fake = json.loads((self.bin / "fake.json").read_text())
        fake["run_stdout"] += [json.dumps({"type": "step_finish", "sessionID": "ses_1", "part": {"tokens": step}})
                               for step in tokens]
        (self.bin / "fake.json").write_text(json.dumps(fake))

    def test_run_appends_its_summed_usage(self):
        self.fake(reply="**Status:** DONE")
        self.add_steps({"input": 2362, "output": 87, "reasoning": 29, "cache": {"read": 1280, "write": 0}},
                       {"input": 241, "output": 90, "reasoning": 0, "cache": {"read": 3584, "write": 5}})
        before = time.time()
        self.assertEqual(self.run_main()[0], 0)
        [line] = self.usage_lines()
        self.assertTrue(before <= line.pop("start") <= line.pop("end") <= time.time())
        self.assertEqual(line, {"task": "2", "session": "ses_1", "model": MODEL, "exit": 0,
                                "input": 2603, "cache_write": 5, "cache_read": 4864, "output": 206})

    def test_failed_and_resumed_runs_each_append_a_usage_line(self):
        self.fake(reply="", exit_code=1)
        self.add_steps({"input": 7, "output": 3, "reasoning": 1, "cache": {"read": 2, "write": 0}})
        self.assertEqual(self.run_main()[0], 4)
        message = self.run_dir / "fix.md"
        message.write_text("Fix finding F1")
        self.fake(reply="**Status:** DONE")
        self.add_steps({"input": 9, "output": 5, "reasoning": 0, "cache": {"read": 0, "write": 0}})
        self.assertEqual(self.run_main(session="ses_1", message_file=message)[0], 0)
        self.assertEqual([(line["exit"], line["input"], line["output"]) for line in self.usage_lines()],
                         [(1, 7, 4), (0, 9, 5)])

    def test_refused_run_appends_no_usage_line(self):
        self.assertEqual(self.run_main(allow=["other"])[0], 5)
        self.assertEqual(self.usage_lines(), [])

    def test_unreadable_step_tokens_leave_no_usage_line_and_do_not_fail_the_run(self):
        for steps in ((), (None,), ({"input": 1},)):
            with self.subTest(steps=steps):
                self.fake(reply="**Status:** DONE")
                self.add_steps(*steps)
                code, out = self.run_main()
                self.assertEqual((code, self.usage_lines()), (0, []))
                self.assertIn("**Status:** DONE", out)

    def test_unwritable_usage_file_does_not_fail_the_run(self):
        self.fake(reply="**Status:** DONE")
        self.add_steps({"input": 1, "output": 1, "reasoning": 0, "cache": {"read": 0, "write": 0}})
        (self.run_dir / "opencode" / "usage.jsonl").mkdir(parents=True)
        self.assertEqual(self.run_main()[0], 0)

    def test_call_uses_standalone_auto_json_model_and_worktree_cwd(self):
        self.fake(reply="**Status:** DONE"); self.run_main()
        call = self.calls()[0]
        self.assertEqual(call["argv"][:7], ["run", "--standalone", "--auto", "--format", "json", "-m", MODEL])
        self.assertEqual(call["cwd"], str(self.worktree))

    def test_child_env_is_scrubbed(self):
        self.fake(reply="**Status:** DONE")
        with mock.patch.dict(os.environ, {"SECRET_TOKEN": "x"}):
            self.run_main()
        self.assertNotIn("SECRET_TOKEN", self.calls()[0]["env"])

    def test_config_file_written_under_run_dir(self):
        self.fake(reply="**Status:** DONE"); self.run_main()
        cfg = json.loads((self.run_dir / "opencode" / "config" / "opencode.json").read_text())
        self.assertEqual(cfg["model"], MODEL)

    def test_model_mismatch_exits_3(self):
        self.fake(reply="**Status:** DONE", variant="low")
        self.assertEqual(self.run_main()[0], 3)

    def test_export_without_assistant_messages_exits_3(self):
        self.fake(reply="**Status:** DONE", export={"messages": [{"type": "user"}]})
        self.assertEqual(self.run_main()[0], 3)

    def test_assistant_without_variant_exits_3(self):
        self.fake(reply="**Status:** DONE", export={"messages": [
            {"type": "assistant", "model": {"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}}]})
        self.assertEqual(self.run_main()[0], 3)

    def test_later_blocked_event_reports_blocked_not_done(self):
        self.fake(reply=["**Status:** DONE", "**Status:** BLOCKED — suite not DONE"])
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("**Status:** BLOCKED", out)

    def test_later_ambiguous_status_event_exits_4(self):
        self.fake(reply=["**Status:** DONE", "**Status:** DONE | BLOCKED"])
        self.assertEqual(self.run_main()[0], 4)

    def test_status_event_then_plain_event_reports_done_with_both_texts(self):
        self.fake(reply=["**Status:** DONE", "Report written."])
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("**Status:** DONE", out)
        self.assertIn("Report written.", out)

    def test_reply_without_status_exits_4(self):
        self.fake(reply="I could not finish")
        self.assertEqual(self.run_main()[0], 4)

    def test_reply_without_status_names_the_reason(self):
        self.fake(reply="I could not finish")
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "I could not finish\nopencode reply has no unambiguous **Status:** line\n")

    def test_empty_reply_prints_only_the_reason(self):
        self.fake(reply="")
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode reply has no unambiguous **Status:** line\n")

    def test_blank_last_reply_keeps_earlier_text(self):
        self.fake(reply=["I could not finish", ""])
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "I could not finish\nopencode reply has no unambiguous **Status:** line\n")

    def test_ambiguous_status_names_the_reason(self):
        self.fake(reply="**Status:** DONE | BLOCKED")
        self.assertEqual(self.run_main()[0], 4)
        self.assertTrue(self.err.endswith("opencode reply has no unambiguous **Status:** line\n"))

    def test_error_event_prints_after_the_reason(self):
        self.fake(reply="I stopped")
        data = json.loads((self.bin / "fake.json").read_text())
        event = json.dumps({"type": "error", "error": {"message": "quota gone"}})
        data["run_stdout"].append(event)
        (self.bin / "fake.json").write_text(json.dumps(data))
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "I stopped\nopencode reply has no unambiguous **Status:** line\n" + event + "\n")

    def test_no_status_prints_opencode_stderr_before_error_events(self):
        self.fake(reply="I stopped")
        data = json.loads((self.bin / "fake.json").read_text())
        event = json.dumps({"type": "error", "error": {"message": "quota gone"}})
        data["run_stdout"].append(event)
        data["run_stderr"] = "rate limited"
        (self.bin / "fake.json").write_text(json.dumps(data))
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(
            self.err,
            "I stopped\nopencode reply has no unambiguous **Status:** line\nrate limited\n" + event + "\n")

    def test_no_status_prints_opencode_stderr_without_error_events(self):
        self.fake(reply="I stopped")
        data = json.loads((self.bin / "fake.json").read_text())
        data["run_stderr"] = "rate limited"
        (self.bin / "fake.json").write_text(json.dumps(data))
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "I stopped\nopencode reply has no unambiguous **Status:** line\nrate limited\n")

    def test_no_status_skips_whitespace_only_stderr(self):
        self.fake(reply="I stopped")
        data = json.loads((self.bin / "fake.json").read_text())
        data["run_stderr"] = "  \n "
        (self.bin / "fake.json").write_text(json.dumps(data))
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "I stopped\nopencode reply has no unambiguous **Status:** line\n")

    def test_opencode_failure_after_session_line_exits_4_and_records_session(self):
        self.fake(reply="", exit_code=1)
        self.assertEqual(self.run_main()[0], 4)
        self.assertIn("OpenCode session: ses_1 (task 2)", (self.run_dir / "progress.md").read_text())

    def test_repo_not_allowed_exits_5_before_any_call(self):
        self.assertEqual(self.run_main(allow=["other"])[0], 5)
        self.assertEqual(self.calls(), [])

    def test_empty_allowlist_exits_5(self):
        self.assertEqual(self.run_main(allow=[])[0], 5)

    def test_worktree_without_origin_exits_5(self):
        subprocess.run(["git", "-C", str(self.worktree), "remote", "remove", "origin"], check=True, env=clean_git_env())
        self.assertEqual(self.run_main()[0], 5)

    def test_bad_model_exits_2_before_any_call(self):
        self.assertEqual(self.run_main(model="opencode-go/deepseek-v4.1-flash")[0], 2)
        self.assertEqual(self.calls(), [])

    def test_relative_brief_exits_2_before_any_call(self):
        self.assertEqual(self.run_main(brief=pathlib.Path("brief.md"))[0], 2)
        self.assertEqual(self.all_calls(), [])

    def test_session_without_message_file_exits_2(self):
        self.assertEqual(self.run_main(session="ses_9")[0], 2)

    def test_resume_sends_the_message_file_not_the_template(self):
        msg = self.run_dir / "fix.md"; msg.write_text("Fix finding F1")
        self.fake(reply="**Status:** DONE"); self.run_main(session="ses_9", message_file=msg)
        argv = self.calls()[0]["argv"]
        self.assertEqual(argv[argv.index("--session") + 1], "ses_9")
        self.assertEqual(argv[-1], "Message from the run-plan controller:\n\nFix finding F1")

    def test_resume_message_starting_with_dash_is_kept_intact(self):
        msg = self.run_dir / "fix.md"; msg.write_text("- F1 broken")
        self.fake(reply="**Status:** DONE"); self.run_main(session="ses_9", message_file=msg)
        self.assertEqual(self.calls()[0]["argv"][-1], "Message from the run-plan controller:\n\n- F1 broken")

    def test_session_line_starts_on_its_own_line_after_unterminated_ledger(self):
        (self.run_dir / "progress.md").write_text("Task 1: complete")
        self.fake(reply="**Status:** DONE"); self.run_main()
        self.assertRegex((self.run_dir / "progress.md").read_text(),
                         r"\ATask 1: complete\nOpenCode pid: \d+ \(task 2\)\nOpenCode session: ses_1 \(task 2\)\nOpenCode pid ended: \d+\n\Z")

    def test_run_records_pid_before_session(self):
        self.fake(reply="**Status:** DONE")
        self.assertEqual(self.run_main()[0], 0)
        lines = (self.run_dir / "progress.md").read_text().splitlines()
        pid_lines = [i for i, line in enumerate(lines) if re.fullmatch(r"OpenCode pid: \d+ \(task 2\)", line)]
        self.assertEqual(len(pid_lines), 1)
        self.assertLess(pid_lines[0], lines.index("OpenCode session: ses_1 (task 2)"))
        pid = re.fullmatch(r"OpenCode pid: (\d+) \(task 2\)", lines[pid_lines[0]]).group(1)
        self.assertEqual(lines[-1], f"OpenCode pid ended: {pid}")

    def test_missing_opencode_binary_exits_4_without_traceback(self):
        real = subprocess.Popen
        def popen(cmd, *a, **k):
            if cmd[0] == "opencode":
                raise FileNotFoundError("opencode")
            return real(cmd, *a, **k)
        with mock.patch.object(oi.subprocess, "Popen", popen):
            code, _ = self.run_main()
        self.assertEqual(code, 4)
        self.assertEqual(self.err, "cannot run opencode: opencode\n")

    def test_ledger_write_failure_kills_and_waits_for_child_then_exits_4(self):
        real, procs = subprocess.Popen, []
        def spy(*a, **k):
            proc = real(*a, **k)
            if a[0][0] != "opencode":
                return proc
            proc.kill = mock.Mock(wraps=proc.kill)
            proc.wait = mock.Mock(wraps=proc.wait)
            procs.append(proc)
            return proc
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.subprocess, "Popen", spy), \
                mock.patch.object(oi, "_record_session", side_effect=OSError("disk full")):
            code, _ = self.run_main()
        self.assertEqual(code, 4)
        procs[0].kill.assert_called_once()
        procs[0].wait.assert_called()
        self.assertIn("disk full", self.err)

    def test_output_read_failure_records_pid_ended(self):
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi, "session_id_from", side_effect=OSError("read failed")):
            code, _ = self.run_main()
        self.assertEqual(code, 4)
        lines = (self.run_dir / "progress.md").read_text().splitlines()
        pid = re.fullmatch(r"OpenCode pid: (\d+) \(task 2\)", lines[0]).group(1)
        self.assertEqual(lines[-1], f"OpenCode pid ended: {pid}")

    def test_output_read_failure_with_unwritable_ended_line_exits_4(self):
        real = oi._append_line
        def append(progress, existing, line):
            if line.startswith("OpenCode pid ended:"):
                raise OSError("disk full")
            return real(progress, existing, line)
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi, "session_id_from", side_effect=OSError("read failed")), \
                mock.patch.object(oi, "_append_line", append):
            code, _ = self.run_main()
        self.assertEqual(code, 4)
        self.assertIn("cannot write the ledger for pid", self.err)

    def test_output_decode_failure_kills_child_records_pid_ended_and_exits_4(self):
        real, procs = subprocess.Popen, []
        def spy(*a, **k):
            proc = real(*a, **k)
            if a[0][0] == "opencode":
                proc.kill = mock.Mock(wraps=proc.kill)
                procs.append(proc)
            return proc
        bad = UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.subprocess, "Popen", spy), \
                mock.patch.object(oi, "session_id_from", side_effect=bad):
            code, _ = self.run_main()
        self.assertEqual(code, 4)
        procs[0].kill.assert_called_once()
        lines = (self.run_dir / "progress.md").read_text().splitlines()
        pid = re.fullmatch(r"OpenCode pid: (\d+) \(task 2\)", lines[0]).group(1)
        self.assertEqual(lines[-1], f"OpenCode pid ended: {pid}")
        self.assertIn("cannot read the opencode output: ", self.err)

    def test_every_kill_branch_kills_the_childs_descendants(self):
        cases = (("_record_pid", OSError("disk full")), ("session_id_from", OSError("read failed")),
                 ("session_id_from", UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")))
        real = subprocess.Popen
        for target, exc in cases:
            with self.subTest(target=target, error=type(exc).__name__):
                events, procs = [], []
                def spy(*a, **k):
                    proc = real(*a, **k)
                    if a[0][0] == "opencode":
                        kill = proc.kill
                        proc.kill = lambda: (events.append("kill"), kill())
                        procs.append(proc)
                    return proc
                def descendants(pid):
                    events.append(("descendants", pid))
                    return [111, 222]
                self.fake(reply="**Status:** DONE")
                with mock.patch.object(oi.subprocess, "Popen", spy), \
                        mock.patch.object(oi, target, side_effect=exc), \
                        mock.patch.object(oi, "descendant_pids", side_effect=descendants), \
                        mock.patch.object(oi, "kill_descendants") as kill_descendants:
                    self.assertEqual(self.run_main()[0], 4)
                self.assertEqual(events, [("descendants", procs[0].pid), "kill"])
                kill_descendants.assert_called_once_with([111, 222])

    def test_every_kill_branch_kills_the_child_when_the_listing_is_interrupted(self):
        cases = (("_record_pid", OSError("disk full")), ("session_id_from", OSError("read failed")),
                 ("session_id_from", UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")))
        real = subprocess.Popen
        (self.bin / "opencode").write_text("#!/bin/sh\necho '{}'\nexec sleep 3\n")
        for target, exc in cases:
            with self.subTest(target=target, error=type(exc).__name__):
                procs = []
                def spy(*a, **k):
                    proc = real(*a, **k)
                    if a[0][0] == "opencode":
                        procs.append(proc)
                    return proc
                with mock.patch.object(oi.subprocess, "Popen", spy), \
                        mock.patch.object(oi, target, side_effect=exc), \
                        mock.patch.object(oi, "descendant_pids", side_effect=KeyboardInterrupt), \
                        self.assertRaises(KeyboardInterrupt):
                    self.run_main()
                self.assertEqual(procs[0].wait(), -signal.SIGKILL)

    def test_non_utf8_byte_on_stderr_keeps_the_reply(self):
        self.fake(reply="**Status:** DONE")
        stub = self.bin / "opencode"
        stub.rename(self.bin / "stub")
        stub.write_text(f"#!/bin/sh\nif [ \"$1\" = run ]; then printf '\\377' >&2; fi\nexec '{self.bin}/stub' \"$@\"\n")
        stub.chmod(0o755)
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("**Status:** DONE", out)
        self.fake(exit_code=1)
        self.assertEqual(self.run_main()[0], 4)
        replaced = io.TextIOWrapper(io.BytesIO(b"\xff"), errors="replace").read()
        self.assertEqual(self.err, f"opencode exited 1\n{replaced}\n")

    def test_relative_run_dir_exits_2_and_writes_nothing(self):
        self.fake(reply="**Status:** DONE")
        argv = ["run", "--run-dir", "rel-run", "--worktree", str(self.worktree), "--task", "2",
                "--brief", str(self.run_dir / "b.md"), "--report", str(self.run_dir / "r.md"), "--model", MODEL,
                "--allow-repo", "tl-relay", "--affects", "tl-relay"]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(oi.main(argv), 2)
        self.assertEqual(self.all_calls(), [])
        self.assertFalse(pathlib.Path("rel-run").exists())

    def test_failure_without_error_events_prints_a_reason(self):
        self.fake(reply="", exit_code=1)
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode exited 1 and printed no error\n")

    def test_run_without_session_line_prints_a_reason(self):
        (self.bin / "fake.json").write_text(json.dumps({"run_stdout": [], "export": {}, "exit_code": 0}))
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode printed no session id\n")

    def test_exit_zero_without_session_names_it_before_a_stderr_warning(self):
        with mock.patch.object(oi, "_run_opencode", return_value=(0, None, "", "warning: x")):
            self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode printed no session id\nwarning: x\n")

    def test_no_session_prints_error_events_after_the_reason(self):
        event = json.dumps({"type": "error", "error": {"message": "quota gone"}})
        with mock.patch.object(oi, "_run_opencode", return_value=(0, None, event + "\n", "")):
            self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode printed no session id\n" + event + "\n")

    def test_failure_strips_opencode_stderr(self):
        with mock.patch.object(oi, "_run_opencode", return_value=(1, "ses_1", "", "boom\n")):
            self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode exited 1\nboom\n")

    def test_failure_prints_stderr_before_error_events(self):
        self.fake(reply="", exit_code=1)
        data = json.loads((self.bin / "fake.json").read_text())
        event = json.dumps({"type": "error", "error": {"message": "quota gone"}})
        data["run_stdout"].append(event)
        data["run_stderr"] = "boom"
        (self.bin / "fake.json").write_text(json.dumps(data))
        self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode exited 1\nboom\n" + event + "\n")

    def test_failure_keeps_stderr_indent(self):
        with mock.patch.object(oi, "_run_opencode", return_value=(1, "ses_1", "", "\n  at frame\n")):
            self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "opencode exited 1\n  at frame\n")

    def test_unrunnable_opencode_prints_no_exit_code(self):
        with mock.patch.object(oi, "_run_opencode", return_value=(None, None, "", "cannot run opencode: boom")):
            self.assertEqual(self.run_main()[0], 4)
        self.assertEqual(self.err, "cannot run opencode: boom\n")

    def test_missing_binary_at_export_exits_3_on_stdout(self):
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi, "_run_bounded", side_effect=FileNotFoundError("opencode")):
            code, out = self.run_main()
        self.assertEqual(code, 3)
        self.assertIn("model check could not run", out)

    def test_export_that_times_out_exits_3_on_stdout(self):
        timeout = subprocess.TimeoutExpired(["opencode"], oi.EXPORT_WAIT)
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi, "_run_bounded", side_effect=timeout) as run:
            code, out = self.run_main()
        self.assertEqual(code, 3)
        run.assert_called_once_with(["opencode", "session", "export", "ses_1", "--standalone"],
                                    self.worktree, mock.ANY, oi.EXPORT_WAIT)
        self.assertIn("model check could not run: export timed out after 60s", out)

    def test_export_timeout_kills_the_childs_descendants(self):
        self.fake(reply="**Status:** DONE")
        pid_file = self.hang_ses_1("export")
        with mock.patch.object(oi, "EXPORT_WAIT", 2.0):
            code, out = self.run_main()
        self.assertEqual(code, 3)
        self.assertIn("export timed out after 2s", out)
        self.assertTrue(oi._wait_gone(int(pid_file.read_text()), 5))

    def test_export_with_a_non_utf8_byte_on_stderr_still_checks_the_model(self):
        self.fake(reply="**Status:** DONE")
        stub = self.bin / "opencode"
        stub.rename(self.bin / "stub")
        stub.write_text(f"#!/bin/sh\nif [ \"$2\" = export ]; then printf '\\377' >&2; fi\nexec '{self.bin}/stub' \"$@\"\n")
        stub.chmod(0o755)
        code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("model check: 1 assistant messages", out)

    def test_export_with_null_messages_exits_3(self):
        self.fake(reply="**Status:** DONE", export={"messages": None})
        self.assertEqual(self.run_main()[0], 3)
        self.assertEqual(oi.model_mismatches({"messages": None}, MODEL), ["no assistant message"])

    def test_export_nonzero_exit_prints_stderr_and_exits_3(self):
        self.fake(reply="**Status:** DONE")
        data = json.loads((self.bin / "fake.json").read_text()); data["export_exit"] = 1
        (self.bin / "fake.json").write_text(json.dumps(data))
        code, out = self.run_main()
        self.assertEqual(code, 3)
        self.assertIn("export boom", out + self.err)

    def test_failure_prints_error_events_from_stdout(self):
        self.fake(reply="", exit_code=1)
        data = json.loads((self.bin / "fake.json").read_text())
        data["run_stdout"].append(json.dumps({"type": "error", "error": {"message": "quota gone"}}))
        (self.bin / "fake.json").write_text(json.dumps(data))
        self.assertEqual(self.run_main()[0], 4)
        self.assertIn("quota gone", self.err)

    def test_relative_worktree_exits_2(self):
        self.fake(reply="**Status:** DONE")
        argv = ["run", "--run-dir", str(self.run_dir), "--worktree", "wt", "--task", "2",
                "--brief", str(self.run_dir / "b.md"), "--report", str(self.run_dir / "r.md"), "--model", MODEL,
                "--allow-repo", "tl-relay", "--affects", "tl-relay"]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(oi.main(argv), 2)
        self.assertEqual(self.all_calls(), [])

    def test_resumed_session_already_in_ledger_is_not_appended_twice(self):
        msg = self.run_dir / "fix.md"; msg.write_text("Fix finding F1")
        self.fake(reply="**Status:** DONE")
        self.run_main(); self.run_main(session="ses_1", message_file=msg)
        self.assertEqual((self.run_dir / "progress.md").read_text().count("OpenCode session: ses_1"), 1)

    def test_first_run_renders_the_template_with_context(self):
        ctx = self.run_dir / "ctx.md"; ctx.write_text("use tabs")
        self.fake(reply="**Status:** DONE"); self.run_main(context_file=ctx)
        prompt = self.calls()[0]["argv"][-1]
        self.assertIn("Task 2 is yours to implement.", prompt)
        self.assertIn("use tabs", prompt)
        self.assertIn(str(self.run_dir / "task-2-brief.md"), prompt)
        self.assertNotIn("[TASK]", prompt)

    def test_idle_message_is_not_a_mismatch(self):
        export = {"messages": [{"type": "idle", "outcome": "succeeded"},
                               {"type": "assistant", "model": {"providerID": "opencode-go", "id": "deepseek-v4.1-flash", "variant": "high"}}]}
        self.assertEqual(oi.model_mismatches(export, MODEL), [])

    def test_mismatch_is_one_line_per_message(self):
        export = {"messages": [
            {"type": "assistant", "model": {"providerID": "opencode-go", "id": "deepseek-v4.1-flash", "variant": "low"}},
            {"type": "assistant", "model": {}},
            {"type": "assistant", "model": {"providerID": "opencode-go", "id": "deepseek-v4.1-flash", "variant": "high"}},
        ]}
        self.assertEqual(oi.model_mismatches(export, MODEL), [
            f"assistant message 0: model is opencode-go/deepseek-v4.1-flash#low, expected {MODEL}",
            f"assistant message 1: model is None/None#None, expected {MODEL}",
        ])

    def test_mismatch_with_non_dict_model(self):
        export = {"messages": [{"type": "assistant", "model": "x"}]}
        self.assertEqual(oi.model_mismatches(export, MODEL),
                         [f"assistant message 0: model is None/None#None, expected {MODEL}"])


class DescendantPidsTest(unittest.TestCase):
    def test_walks_breadth_first_once_per_pid_and_skips_bad_lines(self):
        table = "  6  5\n  5  6\n\n  x  y\n  7  5\n  8  6\n  9  7\n"
        done = subprocess.CompletedProcess(["ps"], 0, table, "")
        with mock.patch.object(oi.subprocess, "run", return_value=done) as run, \
                mock.patch.object(oi.os, "getpid", return_value=1):
            self.assertEqual(oi.descendant_pids(5), [6, 7, 8, 9])
        self.assertEqual(run.call_args[0][0], ["ps", "-A", "-o", "pid=,ppid="])

    def test_skips_the_caller_its_subtree_and_its_ancestors(self):
        table = "  5  1\n  6  5\n 10  5\n  7  6\n  9  6\n  8  7\n"
        done = subprocess.CompletedProcess(["ps"], 0, table, "")
        with mock.patch.object(oi.subprocess, "run", return_value=done), \
                mock.patch.object(oi.os, "getpid", return_value=7):
            self.assertEqual(oi.descendant_pids(5), [10, 9])

    def test_skips_the_caller_with_a_parent_cycle_above_it(self):
        table = "  7  6\n  6  5\n  5  6\n  8  5\n"
        done = subprocess.CompletedProcess(["ps"], 0, table, "")
        with mock.patch.object(oi.subprocess, "run", return_value=done), \
                mock.patch.object(oi.os, "getpid", return_value=7):
            self.assertEqual(oi.descendant_pids(5), [8])

    def test_is_caller_ancestor_walks_up_from_the_caller(self):
        table = "  5  1\n  6  5\n  7  6\n  9  5\n"
        done = subprocess.CompletedProcess(["ps"], 0, table, "")
        with mock.patch.object(oi.subprocess, "run", return_value=done) as run, \
                mock.patch.object(oi.os, "getpid", return_value=7):
            self.assertEqual([oi.is_caller_ancestor(pid) for pid in (1, 5, 6, 7, 9)],
                             [True, True, True, False, False])
        self.assertEqual(run.call_args[0][0], ["ps", "-A", "-o", "pid=,ppid="])

    def test_is_caller_ancestor_is_false_when_ps_fails(self):
        with mock.patch.object(oi.subprocess, "run", side_effect=OSError("no ps")):
            self.assertFalse(oi.is_caller_ancestor(1))
        failed = subprocess.CompletedProcess(["ps"], 1, "", "boom")
        with mock.patch.object(oi.subprocess, "run", return_value=failed):
            self.assertFalse(oi.is_caller_ancestor(1))

    def test_lists_children_before_grandchildren(self):
        pids_file = pathlib.Path(tempfile.mkdtemp()) / "pids"
        self.addCleanup(subprocess.run, ["rm", "-rf", str(pids_file.parent)])
        record = f"open({str(pids_file)!r}, 'a').write(str(__import__('os').getpid()) + '\\n')"
        grandchild = f"import time; {record}; time.sleep(30)"
        child = f"import subprocess, sys, time; {record}; subprocess.Popen([sys.executable, '-c', {grandchild!r}]); time.sleep(30)"
        spawn = f"import subprocess, sys, time; subprocess.Popen([sys.executable, '-c', {child!r}]); time.sleep(30)"
        root = subprocess.Popen([sys.executable, "-c", spawn])
        def recorded():
            text = pids_file.read_text() if pids_file.exists() else ""
            return [int(line) for line in text.split("\n")[:-1] if line.isdigit()]
        def reap():
            for pid in recorded():
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            root.kill()
            root.wait()
        self.addCleanup(reap)
        found, deadline = [], time.monotonic() + 10
        while time.monotonic() < deadline:
            expected = recorded()
            found = oi.descendant_pids(root.pid)
            if len(expected) == 2 and found == expected:
                break
            time.sleep(0.1)
        self.assertEqual(len(recorded()), 2)
        self.assertEqual(found, recorded())

    def test_returns_empty_when_ps_fails(self):
        with mock.patch.object(oi.subprocess, "run", side_effect=OSError("no ps")):
            self.assertEqual(oi.descendant_pids(1), [])
        failed = subprocess.CompletedProcess(["ps"], 1, "", "boom")
        with mock.patch.object(oi.subprocess, "run", return_value=failed):
            self.assertEqual(oi.descendant_pids(1), [])

    def test_kill_descendants_sends_sigkill_and_skips_gone_pids(self):
        with mock.patch.object(oi.os, "kill", side_effect=[ProcessLookupError, PermissionError, None]) as kill:
            oi.kill_descendants([7, 8, 9])
        self.assertEqual(kill.call_args_list, [mock.call(pid, signal.SIGKILL) for pid in (7, 8, 9)])


class ParsersTest(unittest.TestCase):
    def test_session_id_from_json_line_or_none(self):
        self.assertEqual(oi.session_id_from('{"type":"step_start","sessionID":"ses_1"}'), "ses_1")
        for bad in ("not json", "[1]", '{"type":"text"}', ""):
            self.assertIsNone(oi.session_id_from(bad), bad)

    def test_final_text_is_the_last_text_event(self):
        out = "\n".join(json.dumps(e) for e in (
            {"type": "text", "part": {"text": "first"}}, {"type": "tool_use"},
            {"type": "text", "part": {"text": "last"}}))
        self.assertEqual(oi.final_text(out), "last")
        self.assertEqual(oi.final_text("noise"), "")

    def test_final_text_skips_a_blank_last_event(self):
        out = "\n".join(json.dumps(e) for e in (
            {"type": "text", "part": {"text": "quota ran out"}},
            {"type": "text", "part": {"text": "  \n"}}))
        self.assertEqual(oi.final_text(out), "quota ran out")

    def test_final_text_all_blank_is_empty(self):
        out = "\n".join(json.dumps(e) for e in (
            {"type": "text", "part": {"text": ""}}, {"type": "text", "part": {"text": " "}}))
        self.assertEqual(oi.final_text(out), "")

    def test_reply_status_accepts_only_known_tokens(self):
        self.assertEqual(oi.reply_status("**Status:** DONE_WITH_CONCERNS\nx"), "DONE_WITH_CONCERNS")
        self.assertEqual(oi.reply_status("**Status:** BLOCKED"), "BLOCKED")
        self.assertIsNone(oi.reply_status("**Status:** FINE"))
        self.assertIsNone(oi.reply_status("no status"))

    def test_reply_status_accepts_bullet_backticks_and_period(self):
        for text in ("- **Status:** DONE", "* **Status:** DONE", "`**Status:** DONE`", "**Status:** DONE.",
                     "- `**Status:** DONE.`"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_accepts_text_after_token_and_backticked_token(self):
        for text, want in (("**Status:** BLOCKED — no DB", "BLOCKED"),
                           ("**Status:** DONE_WITH_CONCERNS: unsure", "DONE_WITH_CONCERNS"),
                           ("**Status:** `DONE`", "DONE"), ("- **Status:** `NEEDS_CONTEXT` q", "NEEDS_CONTEXT")):
            self.assertEqual(oi.reply_status(text), want, text)
        self.assertIsNone(oi.reply_status("**Status:** DONEISH"))

    def test_final_text_prefers_latest_text_event_with_status(self):
        out = "\n".join(json.dumps(e) for e in (
            {"type": "text", "part": {"text": "**Status:** DONE"}},
            {"type": "text", "part": {"text": "Report written."}}))
        self.assertEqual(oi.reply_status(oi.final_text(out)), "DONE")

    def test_reply_status_rejects_echoed_menu_and_trailing_text(self):
        self.assertIsNone(oi.reply_status("**Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT"))
        self.assertIsNone(oi.reply_status("**Status:** DONE |"))
        self.assertEqual(oi.reply_status("intro\n**Status:** NEEDS_CONTEXT  \nq"), "NEEDS_CONTEXT")

    def test_reply_status_rejects_second_status_token_on_the_line(self):
        for text in ("**Status:** DONE or BLOCKED", "**Status:** DONE, DONE_WITH_CONCERNS, BLOCKED, NEEDS_CONTEXT",
                     "**Status:** DONE / BLOCKED",
                     "- `**Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT`, one token chosen"):
            self.assertIsNone(oi.reply_status(text), text)
        self.assertEqual(oi.reply_status("**Status:** BLOCKED — no DB"), "BLOCKED")

    def test_reply_status_prose_after_token_may_name_another_token(self):
        for text, want in (("**Status:** BLOCKED until the Task 2 migration is DONE", "BLOCKED"),
                           ("**Status:** DONE_WITH_CONCERNS: not DONE yet", "DONE_WITH_CONCERNS"),
                           ("**Status:** `DONE`", "DONE"),
                           ("**Status:** DONE\n**Status:** BLOCKED — x", "BLOCKED")):
            self.assertEqual(oi.reply_status(text), want, text)

    def test_reply_status_backticked_second_token_is_ambiguous(self):
        for text in ("**Status:** `DONE` or `BLOCKED`", "**Status:** DONE, `BLOCKED`",
                     "**Status:** `DONE`, `BLOCKED`", "**Status:** DONE or `BLOCKED`"):
            self.assertIsNone(oi.reply_status(text), text)
        self.assertEqual(oi.reply_status("**Status:** `DONE`"), "DONE")
        self.assertEqual(oi.reply_status("**Status:** BLOCKED until the Task 2 migration is DONE"), "BLOCKED")

    def test_reply_status_menu_and_separators_are_ambiguous(self):
        for text in ("**Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT", "**Status:** DONE / BLOCKED",
                     "**Status:** DONE, BLOCKED", "**Status:** DONE or BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)

    def test_reply_status_and_dashes_and_semicolons_between_tokens_are_ambiguous(self):
        for text in ("**Status:** DONE and BLOCKED", "**Status:** DONE — BLOCKED on fixture",
                     "**Status:** DONE – BLOCKED", "**Status:** DONE - BLOCKED", "**Status:** DONE; BLOCKED",
                     "**Status:** DONE & `NEEDS_CONTEXT`", "**Status:** `DONE` and `BLOCKED`",
                     "**Status:** DONE -- BLOCKED", "**Status:** DONE, and BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text, want in (("**Status:** DONE — need the test directory convention", "DONE"),
                           ("**Status:** BLOCKED and waiting on the Task 2 migration", "BLOCKED"),
                           ("**Status:** DONE; see Concerns", "DONE"),
                           ("**Status:** BLOCKED until the Task 2 migration is DONE", "BLOCKED")):
            self.assertEqual(oi.reply_status(text), want, text)

    def test_reply_status_uppercase_and_more_joiners_between_tokens_are_ambiguous(self):
        for text in ("**Status:** DONE AND BLOCKED", "**Status:** DONE OR BLOCKED", "**Status:** DONE And BLOCKED",
                     "**Status:** DONE, but BLOCKED on fixture", "**Status:** DONE BUT BLOCKED",
                     "**Status:** DONE: BLOCKED", "**Status:** DONE → BLOCKED", "**Status:** DONE + BLOCKED",
                     "**Status:** DONE and/or BLOCKED", "**Status:** DONE AND/OR `BLOCKED`"):
            self.assertIsNone(oi.reply_status(text), text)
        for text, want in (("**Status:** DONE but see Concerns", "DONE"),
                           ("**Status:** DONE + tests green", "DONE"),
                           ("**Status:** DONE → review next", "DONE"),
                           ("**Status:** DONE butter BLOCKED", "DONE"),
                           ("**Status:** DONE_WITH_CONCERNS: not DONE yet", "DONE_WITH_CONCERNS")):
            self.assertEqual(oi.reply_status(text), want, text)

    def test_reply_status_ascii_arrows_between_tokens_are_ambiguous(self):
        for text in ("**Status:** DONE -> BLOCKED", "**Status:** DONE => BLOCKED", "**Status:** DONE->BLOCKED",
                     "**Status:** DONE => `NEEDS_CONTEXT`"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE -> review next", "**Status:** DONE => see report"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_lowercase_second_token_is_ambiguous(self):
        for text in ("**Status:** DONE, but blocked on fixture", "**Status:** DONE and Blocked",
                     "**Status:** DONE or needs_context", "**Status:** DONE -> `blocked`"):
            self.assertIsNone(oi.reply_status(text), text)
        for text, want in (("**Status:** BLOCKED until done", "BLOCKED"),
                           ("**Status:** DONE and doneness", "DONE"),
                           ("**Status:** DONE butter blocked", "DONE"),
                           ("**Status:** BLOCKED: blocked by X", "BLOCKED"),
                           ("**Status:** DONE — done with the migration", "DONE")):
            self.assertEqual(oi.reply_status(text), want, text)
        self.assertIsNone(oi.reply_status("**Status:** done"))

    def test_reply_status_lowercase_token_after_ampersand_or_plus_is_ambiguous(self):
        for text in ("**Status:** DONE & blocked", "**Status:** DONE + blocked on fixture",
                     "**Status:** DONE&blocked", "**Status:** DONE & `needs_context`", "**Status:** DONE, & blocked",
                     "**Status:** DONE → blocked"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE + tests green", "**Status:** DONE & blockers listed in the report",
                     "**Status:** DONE, blocked on fixture", "**Status:** DONE — blocked on X"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_hyphen_after_second_token_is_prose(self):
        for text in ("**Status:** DONE + done-criteria met", "**Status:** DONE & blocked-list cleared",
                     "**Status:** DONE and done-criteria met"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        for text in ("**Status:** DONE + blocked", "**Status:** DONE and BLOCKED.",
                     "**Status:** DONE, BLOCKED - see X"):
            self.assertIsNone(oi.reply_status(text), text)

    def test_reply_status_emphasised_second_token_is_ambiguous(self):
        for text in ("**Status:** DONE & **blocked**", "**Status:** DONE and **BLOCKED**",
                     "**Status:** DONE, *BLOCKED*", "**Status:** DONE -> **`blocked`**"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE and **see Concerns**", "**Status:** DONE & **tests** green",
                     "**Status:** DONE, *blocked* on fixture"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_second_token_glued_to_a_hyphen_is_ambiguous(self):
        for text in ("**Status:** DONE, BLOCKED-on fixture", "**Status:** DONE and BLOCKED-- see notes",
                     "**Status:** DONE, BLOCKED-", "**Status:** DONE, BLOCKED-ish",
                     "**Status:** DONE -> BLOCKED-on-fixture", "**Status:** DONE & **BLOCKED**-ish",
                     "**Status:** DONE and blocked-- see notes"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE, blocked-on fixture", "**Status:** DONE & Blocked-list cleared"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_hyphen_glued_to_the_status_token_is_ambiguous(self):
        for text in ("**Status:** DONE-WITH-CONCERNS", "**Status:** DONE-ish", "**Status:** BLOCKED-on fixture",
                     "**Status:** `DONE`-WITH-CONCERNS"):
            self.assertIsNone(oi.reply_status(text), text)
        for text, want in (("**Status:** DONE - all green", "DONE"), ("**Status:** DONE->review next", "DONE"),
                           ("**Status:** `DONE` - ok", "DONE"), ("**Status:** BLOCKED — no DB", "BLOCKED")):
            self.assertEqual(oi.reply_status(text), want, text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in (
            "**Status:** DONE", "**Status:** DONE-WITH-CONCERNS"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))

    def test_reply_status_separator_glued_to_the_status_token_is_ambiguous(self):
        for text in ("**Status:** DONE—WITH-CONCERNS", "**Status:** DONE‑WITH‑CONCERNS", "**Status:** DONE--waiting",
                     "**Status:** DONE-", "**Status:** DONE -WITH-CONCERNS", "**Status:** DONE‐WITH‐CONCERNS"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE—see notes", "**Status:** DONE -- see notes", "**Status:** DONE - all green",
                     "**Status:** DONE->review next", "**Status:** DONE.", "**Status:** DONE—CI green"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        self.assertEqual(oi.reply_status("**Status:** BLOCKED—DB down"), "BLOCKED")

    def test_reply_status_underscore_after_an_uppercase_second_token_is_ambiguous(self):
        for text in ("**Status:** DONE, BLOCKED_ON fixture", "**Status:** DONE and BLOCKED_x"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE and blocked_on fixture", "**Status:** DONE, BLOCKEDX"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_period_and_parenthesis_join_tokens(self):
        for text in ("**Status:** DONE. BLOCKED", "**Status:** DONE (BLOCKED)", "**Status:** DONE (or BLOCKED on X)",
                     "**Status:** DONE.BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE.", "**Status:** DONE (see notes)", "**Status:** DONE. Next: tests",
                     "**Status:** DONE. blocked tests fixed"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_question_exclamation_ellipsis_and_brackets_join_tokens(self):
        for text in ("**Status:** DONE? BLOCKED", "**Status:** DONE! BLOCKED", "**Status:** DONE…BLOCKED",
                     "**Status:** DONE [BLOCKED]", "**Status:** DONE（BLOCKED）", "**Status:** DONE?! NEEDS_CONTEXT"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE?", "**Status:** DONE!", "**Status:** DONE! All green", "**Status:** DONE…",
                     "**Status:** DONE [see PR]", "**Status:** DONE? blocked tests fixed"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_dash_joined_words_after_the_status_token_are_ambiguous(self):
        for text in ("**Status:** DONE—WITH—CONCERNS", "**Status:** DONE–WITH–CONCERNS",
                     "**Status:** DONE—WITH–CONCERNS"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE—see notes", "**Status:** DONE—CI green", "**Status:** DONE—Next—tests"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        self.assertEqual(oi.reply_status("**Status:** BLOCKED—DB down"), "BLOCKED")

    def test_reply_status_dangling_hyphen_is_ambiguous(self):
        for text in ("**Status:** DONE- ", "**Status:** DONE-.", "**Status:** DONE-,", "**Status:** DONE - ",
                     "**Status:** DONE‑)", "**Status:** `DONE`-."):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE - all green", "**Status:** DONE -- see notes", "**Status:** DONE->review next",
                     "**Status:** DONE- see notes"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_dangling_hyphen_before_closing_markup_is_ambiguous(self):
        for text in ("**Status:** `DONE-`", "**Status:** DONE-**", "**Status:** DONE-]", "**Status:** DONE-…",
                     "**Status:** DONE -`"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE- see notes", "**Status:** DONE -(all green)", "**Status:** DONE -✅",
                     "**Status:** DONE `x`"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_full_width_punctuation_joins_tokens(self):
        for text in ("**Status:** DONE？BLOCKED", "**Status:** DONE，BLOCKED", "**Status:** DONE；NEEDS_CONTEXT",
                     "**Status:** DONE。BLOCKED", "**Status:** DONE！BLOCKED", "**Status:** DONE［BLOCKED］",
                     "**Status:** DONE、BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE。下一步", "**Status:** DONE，测试通过", "**Status:** DONE！All green",
                     "**Status:** DONE？ok"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_trailing_dash_is_ambiguous(self):
        for text in ("**Status:** DONE—", "**Status:** DONE –", "**Status:** DONE — ", "**Status:** DONE—.",
                     "**Status:** `DONE—`", "**Status:** DONE—**"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE—see notes", "**Status:** DONE — all green", "**Status:** DONE -- see notes",
                     "**Status:** DONE->review next"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        self.assertEqual(oi.reply_status("**Status:** BLOCKED—DB down"), "BLOCKED")

    def test_reply_status_cjk_text_after_an_uppercase_second_token_is_ambiguous(self):
        for text in ("**Status:** DONE，BLOCKED因为缺少", "**Status:** DONE, BLOCKED因为",
                     "**Status:** DONE and BLOCKED完成"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE, BLOCKEDX", "**Status:** DONE, BLOCKED2", "**Status:** DONE，测试通过"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_full_width_bar_ampersand_and_plus_join_tokens(self):
        for text in ("**Status:** DONE｜BLOCKED", "**Status:** DONE＆BLOCKED", "**Status:** DONE＆blocked",
                     "**Status:** DONE＋BLOCKED", "**Status:** DONE｜"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE ＆ more", "**Status:** DONE＋ok"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_cjk_opening_brackets_join_tokens(self):
        for text in ("**Status:** DONE「BLOCKED」", "**Status:** DONE【BLOCKED】",
                     "**Status:** DONE《NEEDS_CONTEXT》", "**Status:** DONE『BLOCKED』", "**Status:** DONE〈BLOCKED〉",
                     "**Status:** DONE〔BLOCKED〕"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE「完成」", "**Status:** DONE【PR #3】"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_quotes_and_full_width_marks_after_a_dash_are_ambiguous(self):
        for text in ('**Status:** DONE-"', "**Status:** DONE-'", "**Status:** DONE—。", "**Status:** DONE—，",
                     "**Status:** DONE —”", "**Status:** DONE-」"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ('**Status:** DONE -"all green"', "**Status:** DONE—see notes", "**Status:** DONE -(all green)",
                     "**Status:** DONE -✅"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_token_glued_to_non_ascii_text_is_ambiguous(self):
        for text in ("**Status:** DONE\n**Status:** BLOCKED因为缺少DB", "**Status:** BLOCKED因为缺少DB",
                     "**Status:** DONE\n**Status:** NEEDS_CONTEXT缺少文件", "**Status:** DONE\n**Status:** BLOCKEDé",
                     "**Status:** DONE\n**Status:** DONE２", "**Status:** DONE\n`**Status:** BLOCKED因为`"):
            self.assertIsNone(oi.reply_status(text), text)
        for text, want in (("**Status:** DONE\n**Status:** DONEX", "DONE"),
                           ("**Status:** BLOCKED，因为缺少DB", "BLOCKED"),
                           ("**Status:** DONE_WITH_CONCERNS：测试", "DONE_WITH_CONCERNS")):
            self.assertEqual(oi.reply_status(text), want, text)

    def test_final_text_never_falls_back_past_a_token_glued_to_cjk_text(self):
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in (
            "**Status:** DONE", "**Status:** BLOCKED因为缺少DB"))
        self.assertEqual(oi.final_text(out), "**Status:** BLOCKED因为缺少DB")
        self.assertIsNone(oi.reply_status(oi.final_text(out)))

    def test_reply_status_lowercase_token_glued_to_cjk_text_is_ambiguous(self):
        for text in ("**Status:** DONE and blocked因为缺少", "**Status:** DONE＆blocked完成",
                     "**Status:** DONE or needs_context文件", "**Status:** DONE and blockedé"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE and doneness", "**Status:** DONE, blocked因为缺少", "**Status:** DONE and 完成"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_more_opening_brackets_join_tokens(self):
        for text in ("**Status:** DONE〖BLOCKED〗", "**Status:** DONE｢BLOCKED｣", "**Status:** DONE〘BLOCKED〙",
                     "**Status:** DONE〚BLOCKED〛", "**Status:** DONE｛BLOCKED｝", "**Status:** DONE｟BLOCKED｠",
                     "**Status:** DONE {BLOCKED}"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE〖完成〗", "**Status:** DONE {see notes}", "**Status:** DONE｛PR #3｝"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_quote_between_token_and_non_ascii_text_is_ambiguous(self):
        for text in ("**Status:** `DONE`未完成", '**Status:** BLOCKED"因为', "**Status:** DONE'完成",
                     "**Status:** DONE”完成", "**Status:** BLOCKED“因为”", "**Status:** DONE＂未完成",
                     "**Status:** DONE\n**Status:** `BLOCKED`因为缺少DB"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** `DONE` 未完成", "**Status:** `DONE`", '**Status:** DONE "完成"',
                     "**Status:** DONE’s fine"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_lowercase_token_glued_to_hyphen_or_underscore_and_cjk_is_ambiguous(self):
        for text in ("**Status:** DONE and blocked-因为缺少", "**Status:** DONE and blocked_因为缺少",
                     "**Status:** DONE or needs_context-文件", "**Status:** DONE and blocked_"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE and blocked-on x", "**Status:** DONE and doneness"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_spaced_cjk_conjunctions_join_tokens(self):
        for text in ("**Status:** DONE 和 BLOCKED", "**Status:** DONE および BLOCKED", "**Status:** DONE 或 blocked",
                     "**Status:** DONE 但是 NEEDS_CONTEXT", "**Status:** DONE、或者 BLOCKED", "**Status:** DONE 与 BLOCKED",
                     "**Status:** DONE 以及 BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE 和测试", "**Status:** DONE 及び 完成", "**Status:** DONE 但 all green"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_token_glued_to_underscore_is_ambiguous(self):
        for text in ("**Status:** DONE\n**Status:** BLOCKED_因为", "**Status:** DONE\n**Status:** `BLOCKED_ON_DB`",
                     "**Status:** DONE\n**Status:** BLOCKED_x", "**Status:** BLOCKED_ON_DB",
                     "**Status:** DONE_", "**Status:** DONE\n**Status:** `BLOCKED`_因为"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", "**Status:** BLOCKED_ON_DB"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        self.assertEqual(oi.reply_status("**Status:** DONE_WITH_CONCERNS"), "DONE_WITH_CONCERNS")
        self.assertEqual(oi.reply_status("**Status:** NEEDS_CONTEXT"), "NEEDS_CONTEXT")

    def test_reply_status_glue_marks_before_non_ascii_text_are_ambiguous(self):
        for text in ('**Status:** `DONE`"未完成"', "**Status:** DONE«未完成»", "**Status:** DONE‹完成›",
                     "**Status:** DONE*未完成", "**Status:** DONE**完成**", "**Status:** BLOCKED\u200b因为"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE «完成»", "**Status:** DONE*", "**Status:** `DONE`\" 完成"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_quoted_second_token_is_ambiguous(self):
        for text in ('**Status:** DONE"BLOCKED"', '**Status:** DONE "BLOCKED"', '**Status:** DONE 和 "BLOCKED"',
                     "**Status:** DONE 'NEEDS_CONTEXT'", "**Status:** DONE «BLOCKED»", "**Status:** DONE “BLOCKED”"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ('**Status:** DONE "完成"', "**Status:** DONE 'see notes'", '**Status:** DONE "all green"'):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_other_opening_quote_styles_join_tokens(self):
        for text in ("**Status:** DONE »BLOCKED«", "**Status:** DONE ”BLOCKED”", "**Status:** DONE 〝BLOCKED〞",
                     "**Status:** DONE ›NEEDS_CONTEXT‹", "**Status:** DONE’BLOCKED’", "**Status:** DONE ‟BLOCKED”"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE »完成«", "**Status:** DONE’s fine", "**Status:** DONE ”all green”"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_lowercase_quoted_token_is_ambiguous(self):
        for text in ('**Status:** DONE "blocked"', '**Status:** DONE 和 "blocked"', '**Status:** DONE and "blocked"',
                     "**Status:** DONE or 'needs_context'", "**Status:** DONE «Blocked»", '**Status:** DONE, "done"'):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ('**Status:** DONE "all green"', "**Status:** DONE 'blocked-on' notes", "**Status:** DONE 'blockers' fixed"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_emphasis_inside_a_quoted_token_is_ambiguous(self):
        for text in ('**Status:** DONE "__blocked__"', '**Status:** DONE "**blocked**"', "**Status:** DONE “*blocked*”",
                     "**Status:** DONE '_needs_context_'", '**Status:** DONE, "**blocked**"', "**Status:** DONE «**_Blocked_**»"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ('**Status:** DONE "**all green**"', '**Status:** DONE "__init__" fixed', '**Status:** DONE "__blocked_by__" fixed',
                     '**Status:** DONE "' + "*" * 3000 + 'blocked"'):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_emphasis_around_a_quoted_token_is_ambiguous(self):
        for text in ('**Status:** DONE **"blocked"**', '**Status:** DONE *"blocked"*', '**Status:** DONE __“blocked”__',
                     "**Status:** DONE **'needs_context'**", '**Status:** DONE, **"blocked"**', '**Status:** DONE **"**blocked**"**',
                     '**Status:** DONE ***"blocked"***'):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ('**Status:** DONE **"all green"**', '**Status:** DONE **"blocked_by"** set', '**Status:** DONE **"blocker"** fixed',
                     '**Status:** DONE ****"blocked"', '**Status:** DONE ,******"blocked"', '**Status:** DONE ' + "*" * 3000 + '"blocked"'):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_lowercase_token_in_corner_brackets_is_ambiguous(self):
        for text in ("**Status:** DONE 「blocked」", "**Status:** DONE 『needs_context』", "**Status:** DONE 「**blocked**」",
                     "**Status:** DONE **「Blocked」**", "**Status:** DONE 和「blocked」", "**Status:** DONE ｢blocked｣",
                     "**Status:** DONE「blocked」", "**Status:** DONE and `「blocked」`", "**Status:** DONE 和`『blocked』`"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE 「完成」", "**Status:** DONE 「all green」", "**Status:** DONE 「blocker」 fixed",
                     "**Status:** DONE 「blocked_by」 set"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_asterisk_lookalikes_count_as_emphasis_in_the_tail(self):
        for text in ("**Status:** DONE ∗∗BLOCKED∗∗", "**Status:** DONE ⁎NEEDS_CONTEXT⁎", "**Status:** DONE ✱✱BLOCKED✱✱",
                     "**Status:** DONE ٭BLOCKED٭", "**Status:** DONE ⋆⋆BLOCKED⋆⋆", '**Status:** DONE "∗∗blocked∗∗"',
                     "**Status:** DONE ∗∗or∗∗ BLOCKED", "**Status:** DONE, ∗∗BLOCKED∗∗"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE ∗∗all green∗∗", "**Status:** DONE ∗∗/∗.py formatted", "**Status:** DONE 2∗3 rows",
                     "**Status:** DONE ⋆ star rating", "**Status:** DONE " + "∗" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_entity_for_an_asterisk_lookalike_counts_as_emphasis(self):
        for text in ("**Status:** DONE &lowast;&lowast;BLOCKED&lowast;&lowast;", "**Status:** DONE &#x2217;&#x2217;BLOCKED&#x2217;&#x2217;",
                     "**Status:** DONE &#8727;NEEDS_CONTEXT&#8727;", "**Status:** DONE &sstarf;BLOCKED&sstarf;",
                     '**Status:** DONE "&lowast;&lowast;blocked&lowast;&lowast;"', "**Status:** DONE — \\∗"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE &lowast;&lowast;all green&lowast;&lowast;", "**Status:** DONE 2&lowast;3 rows",
                     "**Status:** DONE " + "&lowast;" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_zero_padded_reference_is_decoded(self):
        for text in ("**Status:** DONE &#00008727;&#00008727;BLOCKED&#00008727;&#00008727;", "**Status:** DONE &#00000124; BLOCKED",
                     "**Status:** DONE &#000000042;&#000000042;BLOCKED&#000000042;&#000000042;",
                     "**Status:** DONE &#" + "0" * 5000 + "44; BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE &#00000065;ll green", "**Status:** DONE &#00000000; x", "**Status:** DONE &#0x7C; fixed",
                     "**Status:** DONE &#" + "0" * 5000 + "65;"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_zero_padded_reference_in_a_status_header_counts(self):
        for text in ("**Status:** DONE\n**Status&#00000058;** BLOCKED",
                     "**Status:** DONE\n&#00000042;&#00000042;Status:&#00000042;&#00000042; BLOCKED",
                     "**Status:** DONE\n**Status&#" + "0" * 5000 + "58;** BLOCKED",
                     "**Status:** DONE\n**Status&#58;** BLOCKED &#00000010;"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", "**Status&#00000058;** BLOCKED"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        for text in ("**Status:** DONE\nnotes &#00000058; fine", "**Status:** DONE\n**Status&#00000059;** BLOCKED"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_second_status_header_on_the_line_is_ambiguous(self):
        for text in ("**Status:** DONE **Status:** BLOCKED", "**Status:** DONE — Status: NEEDS_CONTEXT", "**Status:** DONE; **Status**: BLOCKED",
                     "**Status:** DONE (status: blocked)", "**Status:** DONE, Status ∶ BLOCKED", "**Status:** DONE &#83;tatus: BLOCKED",
                     "**Status:** DONE ＳＴＡＴＵＳ： BLOCKED", "**Status:** DONE Status:BLOCKED", "**Status:** DONE, status\t:  `BLOCKED`",
                     "**Status:** DONE _Status:_ BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE, build status: green", "**Status:** DONE substatus: blocked", "**Status:** DONE status update: blocked",
                     "**Status:** DONE, status: doneness", "**Status:** DONE " + "status " * 3000 + "x",
                     "**Status:** DONE status" + " " * 3000 + ":" + "*" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_second_status_header_with_a_wrapped_token_is_ambiguous(self):
        for text in ('**Status:** DONE, Status: "BLOCKED"', "**Status:** DONE, Status: ~~BLOCKED~~", "**Status:** DONE, Status: [BLOCKED]",
                     "**Status:** DONE (status: 'blocked')", "**Status:** DONE, Status: «BLOCKED»", "**Status:** DONE, Status: 「BLOCKED」",
                     '**Status:** DONE, Status: **"BLOCKED"**', "**Status:** DONE, Status: {NEEDS_CONTEXT}"):
            self.assertIsNone(oi.reply_status(text), text)
        for mark in "~\"'“‘„‚«‹»”’›〝‟‛「『【《〈〔〖〘〚⦅([{":
            self.assertIsNone(oi.reply_status("**Status:** DONE, Status: " + mark + "BLOCKED"), mark)
        for text in ("**Status:** DONE, status: (see notes)", '**Status:** DONE, status: "green"', "**Status:** DONE, status: [blocker] fixed",
                     "**Status:** DONE status:" + "~" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_wrapped_token_in_a_status_header_counts(self):
        for mark in "~\"'“‘„‚«‹»”’›〝‟‛「『【《〈〔〖〘〚⦅([{":
            self.assertIsNone(oi.reply_status("**Status:** DONE\nStatus: " + mark + "BLOCKED"), mark)
        for text in ("**Status:** DONE\n**Status:** [BLOCKED]", "**Status:** DONE\n- Status: ~~BLOCKED~~", '**Status:** DONE\n**Status**: "BLOCKED"'):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ('**Status:** "DONE"', "**Status:** [DONE]"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", 'Status: "BLOCKED"'))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        for text in ("**Status:** DONE\nStatus: (see notes)", '**Status:** DONE\nStatus: "green"', "**Status:** DONE\nStatus: " + "~" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_emphasis_inside_wrapped_header_token_is_ambiguous(self):
        for text in ('**Status:** DONE, Status: "**BLOCKED**"', "**Status:** DONE, Status: [_BLOCKED_]", "**Status:** DONE (status: '*blocked*')",
                     "**Status:** DONE, Status: ~~**BLOCKED**~~", '**Status:** DONE, Status: "***BLOCKED***"', '**Status:** DONE\nStatus: "**BLOCKED**"',
                     "**Status:** DONE\n- Status: [__BLOCKED__]", "**Status:** DONE\nStatus: 「∗∗BLOCKED∗∗」", "**Status:** DONE\nStatus: [___BLOCKED___]"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", 'Status: "**BLOCKED**"'))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        for text in ('**Status:** DONE, status: "**green**"', "**Status:** DONE\nStatus: [****BLOCKED]", "**Status:** DONE, status: " + '"*' * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_skips_status_headers_inside_fenced_code(self):
        for text in ("**Status:** DONE\n```ts\nstatus: 'done',\n```", "**Status:** DONE\n~~~yaml\nstatus: blocked\n~~~", "**Status:** DONE\n````\nStatus: BLOCKED\n````",
                     "**Status:** DONE\n```\nStatus: BLOCKED\n````", "**Status:** DONE\n~~~ `y`\nStatus: BLOCKED\n~~~", "**Status:** DONE\n```\nStatus: BLOCKED\n``` \t",
                     "**Status:** DONE\n```\nx\n```\n```ts\nstatus: 'done',\n```", "**Status:** DONE\n```html\n<div>\nstatus: 'done',\n```", "```\n**Status:** DONE\n```"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        out = json.dumps({"type": "text", "part": {"text": "**Status:** DONE\n```ts\nstatus: 'blocked',\n```"}})
        self.assertEqual(oi.reply_status(oi.final_text(out)), "DONE")
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", "```ts\nstatus: 'blocked',\n```"))
        self.assertEqual(oi.final_text(out), "```ts\nstatus: 'blocked',\n```")
        for text in ("**Status:** DONE\n```\nx\n```\nStatus: BLOCKED", "**Status:** DONE\n```\nStatus: BLOCKED", "**Status:** DONE\n``` `x`\nStatus: BLOCKED\n```",
                     "**Status:** DONE\n``\nStatus: BLOCKED\n```", "**Status:** DONE\n````\nStatus: BLOCKED\n```\n````", "**Status:** DONE\n```\nStatus: BLOCKED\n``` x\n```",
                     "**Status:** DONE\n```\nStatus: BLOCKED\n``` \n```", "**Status:** DONE\n~~~\nStatus: BLOCKED\n```\n~~~", "**Status:** DONE\n~~~\nStatus: BLOCKED\n```ts\n```",
                     "**Status:** DONE\n> ```\n> Status: BLOCKED\n> ```", "**Status:** DONE\n    ```\nStatus: BLOCKED\n    ```",
                     "**Status:** DONE\n  ~~~\n~~~\nStatus: BLOCKED\n~~~", "**Status:** DONE\n  <!--\n```\nStatus: BLOCKED\n```", "**Status:** DONE ```x```\n```\nStatus: BLOCKED\n```",
                     "**Status:** DONE\n- RED: ```bash\n  x\n  ```\n  Status: BLOCKED on flaky test\n- GREEN: ```bash\n  y\n  ```", "**Status:** DONE\n```\nx\n  ```\nStatus: BLOCKED\n```",
                     "**Status:** DONE\n>     ```\n> Status: BLOCKED\n>     ```", "**Status:** DONE\n- x\n  ```\nStatus: BLOCKED\n  ```"):
            self.assertIsNone(oi.reply_status(text), text)
        for sep in "\v\f\x1c\x1d\x1e\x85\u2028\u2029":
            self.assertIsNone(oi.reply_status("**Status:** DONE\nx" + sep + "```\nStatus: BLOCKED\n```"), repr(sep))
        for text in ("**Status:** DONE_WITH_CONCERNS\n- RED: ```bash\n  x\n  ```\n**Status:** BLOCKED", "**Status:** DONE\n```\n**Status:** BLOCKED\n```",
                     "**Status:** DONE\n> ```\n**Status:** BLOCKED\n```", "**Status:** DONE\n\n    ```\n**Status:** BLOCKED\n```"):
            self.assertEqual(oi.reply_status(text), "BLOCKED", text)

    def test_reply_status_skips_status_headers_inside_list_item_fences(self):
        for text in ("**Status:** DONE\n- ```ts\n  status: 'done',\n  ```", "**Status:** DONE\n* ~~~yaml\n  status: blocked\n  ~~~", "**Status:** DONE\n+ ````\n  Status: BLOCKED\n  `````",
                     "**Status:** DONE\n- ```ts\n\n  status: 'done',\n \t\n  ```", "**Status:** DONE\n- ```ts\n  status: 'done',\n  ``` \t", "**Status:** DONE\n- x\n- ```ts\n  status: 'done',\n  ```"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        out = json.dumps({"type": "text", "part": {"text": "**Status:** DONE\n- ```ts\n  status: 'blocked',\n  ```"}})
        self.assertEqual(oi.reply_status(oi.final_text(out)), "DONE")
        for text in ("**Status:** DONE\n- ```ts\nstatus: 'done',\n  ```", "**Status:** DONE\n- ```ts\n  status: 'done',\n```", "**Status:** DONE\n- ```ts\n  status: 'done',\n   ```",
                     "**Status:** DONE\n- ```ts\n  status: 'done',", "**Status:** DONE\n-  ```ts\n   status: 'done',\n   ```", "**Status:** DONE\n1. ```ts\n   status: 'done',\n   ```",
                     "**Status:** DONE\n- ``` `x`\n  status: 'done',\n  ```", "**Status:** DONE\n- ```ts\n\tstatus: 'done',\n  ```", "**Status:** DONE\n- ```\n  x\n  ```\n  Status: BLOCKED",
                     "**Status:** DONE\n- ```\n  x\n  ```\n  ```\n  Status: BLOCKED\n  ```", "**Status:** DONE\n- ```ts\n  status: 'done',\n  ~~~", "**Status:** DONE\n  - ```ts\n    status: 'done',\n    ```",
                     "**Status:** DONE\n- ```ts\n  status: 'done',\n\nStatus: BLOCKED\n  ```"):
            self.assertIsNone(oi.reply_status(text), text)
        self.assertEqual(oi.reply_status("**Status:** DONE\n- ```\n  **Status:** BLOCKED\n  ```"), "BLOCKED")

    def test_reply_status_markup_before_second_token_is_ambiguous(self):
        for text in ("**Status:** DONE**BLOCKED**", "**Status:** DONE `BLOCKED`", "**Status:** DONE _BLOCKED_",
                     "**Status:** DONE *NEEDS_CONTEXT*", "**Status:** DONE ~~BLOCKED~~", "**Status:** `DONE` `BLOCKED`",
                     "**Status:** DONE **`BLOCKED`**", '**Status:** DONE **"BLOCKED"**', "**Status:** DONE __BLOCKED__"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE **all green**", "**Status:** DONE `see notes`", "**Status:** `DONE`",
                     "**Status:** DONE *done in two steps*", "**Status:** DONE **`see notes`**",
                     "**Status:** DONE `BLOCKED_REASON` enum added", "**Status:** DONE `BLOCKED-ON`", "**Status:** DONE **BLOCKED_ON** fixed"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_folds_compatibility_punctuation_in_the_tail(self):
        for text in ("**Status:** DONE ＝＞ BLOCKED", "**Status:** DONE ＊BLOCKED＊", "**Status:** DONE／blocked",
                     "**Status:** DONE｡BLOCKED", "**Status:** DONE ﹐ BLOCKED", "**Status:** DONE｟BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE，测试通过", "**Status:** DONE（完成）", "**Status:** DONE ＂all green＂"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        for text in ("**Status:** DONE２", "**Status:** DONE, BLOCKEDⒶ", "**Status:** DONE and blocked－x"):
            self.assertIsNone(oi.reply_status(text), text)

    def test_status_patterns_hold_no_foldable_characters(self):
        for pattern in (oi._STATUS_HEADER.pattern, oi._UPPERCASE_JOINER, oi._ANYCASE_JOINER, oi._AMBIGUOUS_TAIL.pattern):
            self.assertEqual([char for char in pattern if oi._fold_tail(char) != char], [], pattern)

    def test_reply_status_full_width_status_header_is_ambiguous(self):
        for text in ("**Status:** DONE\n＊＊Status：＊＊ BLOCKED", "＊＊Status：＊＊ DONE", "**Status:** DONE\n**Status：** BLOCKED",
                     "**Status:** DONE\n- ＊＊Status:＊＊ BLOCKED", "**Status:** DONE\n**Status:** ＢＬＯＣＫＥＤ",
                     "**Status:** DONE\n＊＊Ｓｔａｔｕｓ：＊＊ ＢＬＯＣＫＥＤ"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", "＊＊Status：＊＊ BLOCKED"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        for text in ("＊＊Status：＊＊ BLOCKED\n**Status:** DONE", "**Status:** DONE，测试通过"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_nfkc_form_of_the_tail_is_ambiguous(self):
        for text in ("**Status:** DONE－BLOCKED", "**Status:** DONE\n**Status:** BLOCKED＿x", "**Status:** DONE ‼ BLOCKED",
                     "**Status:** DONE, ＢＬＯＣＫＥＤ", "**Status:** DONE＿WITH＿CONCERNS", "**Status:** DONE and blocked－x"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE ‼ all green", "**Status:** DONE ™ notes", "**Status:** DONE－ see notes"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_format_characters_are_stripped_before_matching(self):
        for text in ("**Status:** DONE\u2060_WITH_CONCERNS", "**Status:** DONE\u200b_WITH_CONCERNS", "**Status:** DONE,\u200bBLOCKED",
                     "**Status:** DONE\n\u200b**Status:** BLOCKED", "**Status:** DONE\n\ufeff**Status:** BLOCKED",
                     "**Status:** DONE\n**Status:**\u200b BLOCKED", "**Status:** DONE\n**Sta\u00adtus:** BLOCKED",
                     "**Status:** DONE\u200bBLOCKED", "**Status:** DONE\u2060BLOCKED", "**Status:** DONE\u2060WITH_CONCERNS"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", "\ufeff**Status:** BLOCKED"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        for text in ("**Status:** DONE\u200b", "**Status:** DONE\u2060 all green", "\u200b**Status:** BLOCKED\n**Status:** DONE"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_status_header_variants_are_ambiguous(self):
        for text in ("**Status:** DONE\n> **Status:** BLOCKED", "**Status:** DONE\n**Status**: BLOCKED", "**Status:** DONE\n**STATUS:** BLOCKED",
                     "**Status:** DONE\n∗∗Status:∗∗ BLOCKED", "**Status:** DONE\n⁎⁎Status:⁎⁎ BLOCKED", "> **Status:** DONE"):
            self.assertIsNone(oi.reply_status(text), text)
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in ("**Status:** DONE", "> **Status:** BLOCKED"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))
        for text in ("> **Status:** BLOCKED\n**Status:** DONE", "**Status:** DONE\n| Status | **Status:** BLOCKED |"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_backslash_tilde_and_double_arrow_join_tokens(self):
        for text in ("**Status:** DONE \\ BLOCKED", "**Status:** DONE\\BLOCKED", "**Status:** DONE ~ BLOCKED",
                     "**Status:** DONE ⇒ BLOCKED", "**Status:** DONE ⇒ blocked", "**Status:** DONE ＼ BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE\\", "**Status:** DONE \\ see notes", "**Status:** DONE ~5 min", "**Status:** DONE ⇒ all green"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_markdown_escapes_are_removed_before_matching(self):
        for text in ("**Status:** DONE\\_WITH\\_CONCERNS", "**Status:** DONE\\_WITH_CONCERNS", "**Status:** DONE\\-blocked",
                     "**Status:** DONE\n\\*\\*Status:\\*\\* BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE\\", "**Status:** DONE\\.", "**Status:** DONE \\_ x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_invisible_characters_outside_cf_are_stripped(self):
        for text in ("**Status:** DONE\u034f_WITH_CONCERNS", "**Status:** DONE\ufe0f_WITH_CONCERNS", "**Status:** DONE\U000e0100BLOCKED",
                     "**Status:** DONE\x00BLOCKED", "**Status:** DONE\u0336", "**Status:** DONE\u0301",
                     "**Status:** DONE\n\u3164**Status:** BLOCKED", "**Status:** DONE\n\u2800**Status:** BLOCKED",
                     "**Status:** DONE\n\x00**Status:** BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE\ufe0f", "**Status:** DONE\u034f all green", "**Status:** DONE\u2800all green",
                     "**Status:** DONE\tall green"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_more_status_header_shapes_are_ambiguous(self):
        for header in ("1. **Status:**", "+ **Status:**", "• **Status:**", "- > **Status:**", "**Status:", "**Status :**",
                       "__Status:__", "*Status:*", "Status:", "## Status:", "✱✱Status:✱✱",
                       "٭٭Status:٭٭", "⋆⋆Status:⋆⋆", "**Status∶**"):
            self.assertIsNone(oi.reply_status("**Status:** DONE\n" + header + " BLOCKED"), header)
        self.assertIsNone(oi.reply_status("**Status:** DONE\n**Status:** blocked"))
        for text in ("**Status:** DONE\nBuild status: blocked", "**Status:** DONE\n## Status", "Status: BLOCKED\n**Status:** DONE"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        for line in ("**Status:** DONE", "  - `**Status:** BLOCKED` x", "* **Status:**NEEDS_CONTEXT", "**Status:** `DONE_WITH_CONCERNS`"):
            self.assertTrue(oi._STATUS_LINE.fullmatch(line) and oi._STATUS_HEADER.fullmatch(line), line)

    def test_reply_status_emphasis_around_a_conjunction_joins_tokens(self):
        for text in ("**Status:** DONE **or** BLOCKED", "**Status:** DONE *or* BLOCKED", "**Status:** DONE _and_ BLOCKED",
                     "**Status:** DONE __but__ blocked", "**Status:** DONE \\_and\\_ BLOCKED", "**Status:** DONE **或** BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE **or** later", "**Status:** DONE, android BLOCKED", "**Status:** DONE *and* all green",
                     "**Status:** DONE " + "*or*" * 30 + " x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_pipe_after_another_joiner_joins_tokens(self):
        for text in ("**Status:** DONE,|BLOCKED", "**Status:** DONE, | BLOCKED", "**Status:** DONE;|BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        self.assertEqual(oi.reply_status("**Status:** DONE, see notes"), "DONE")

    def test_reply_status_html_entities_are_decoded_before_matching(self):
        for text in ("**Status:** DONE&#95;WITH_CONCERNS", "**Status:** DONE&lowbar;WITH_CONCERNS", "**Status:** DONE &amp; BLOCKED",
                     "**Status:** DONE&#x2F;BLOCKED", "**Status:** DONE\n&#42;&#42;Status:&#42;&#42; BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE &amp; all green", "**Status:** DONE&nbsp;all green", "**Status:** DONE &copy; notes",
                     "**Status:** DONE &#" + "1" * 5000):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_pipe_or_slash_after_another_joiner_is_ambiguous(self):
        for text in ("**Status:** DONE, | blocked", "**Status:** DONE, | see notes", "**Status:** DONE, / blocked",
                     "**Status:** DONE; |", "**Status:** DONE. / blocked"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE, see notes / more", "**Status:** DONE (see notes)", "**Status:** DONE, " + ", " * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_underscore_emphasis_on_a_joined_token_is_ambiguous(self):
        for text in ("**Status:** DONE _or_ _BLOCKED_", "**Status:** DONE **or** _blocked_", "**Status:** DONE, _BLOCKED_",
                     "**Status:** DONE and _blocked_"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE, _see notes_", "**Status:** DONE and _all green_", "**Status:** DONE, " + "_" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_emphasis_around_a_punctuation_joiner_joins_tokens(self):
        for text in ("**Status:** DONE **/** BLOCKED", "**Status:** DONE **,** BLOCKED", "**Status:** DONE **|** BLOCKED",
                     "**Status:** DONE _;_ BLOCKED"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE **,** all green", "**Status:** DONE " + "*,*" * 30 + " x", "**Status:** DONE " + "_._" * 3000 + " x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_double_underscore_bold_after_a_conjunction_is_ambiguous(self):
        for text in ("**Status:** DONE and __blocked__", "**Status:** DONE **or** __blocked__", "**Status:** DONE _or_ ___blocked___",
                     "**Status:** DONE and __blocked__ items"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE and blocked_by_x", "**Status:** DONE and blocked__init", "**Status:** DONE and blocked-_x",
                     "**Status:** DONE and blocked" + "_" * 3000 + "x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_emphasised_pipe_or_slash_is_ambiguous(self):
        for text in ("**Status:** DONE **|** blocked", "**Status:** DONE, **|** see notes", "**Status:** DONE */* see notes",
                     "**Status:** DONE _|_ x"):
            self.assertIsNone(oi.reply_status(text), text)
        for text in ("**Status:** DONE **,** all green", "**Status:** DONE, " + "*,*" * 30 + " x"):
            self.assertEqual(oi.reply_status(text), "DONE", text)

    def test_reply_status_unclosed_emphasis_before_a_slash_keeps_the_status(self):
        for text in ("**Status:** DONE **/*.py formatted", "**Status:** DONE `**/*.py` formatted", "**Status:** DONE, **/*.ts linted",
                     "**Status:** DONE — **/*.test.ts pass", "**Status:** DONE _/tmp/x_ written", "**Status:** DONE `*/5 * * * *` cron set"):
            self.assertEqual(oi.reply_status(text), "DONE", text)
        for text in ("**Status:** DONE *_|_* blocked", "**Status:** DONE _**|**_ blocked", "**Status:** DONE. **|**", "**Status:** DONE `*|*`",
                     "**Status:** DONE / see notes"):
            self.assertIsNone(oi.reply_status(text), text)

    def test_final_text_never_falls_back_past_an_ambiguous_last_status(self):
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in (
            "**Status:** DONE", "**Status:** DONE | BLOCKED"))
        self.assertIsNone(oi.reply_status(oi.final_text(out)))

    def test_final_text_status_in_prose_of_last_event_is_not_skipped(self):
        out = "\n".join(json.dumps({"type": "text", "part": {"text": t}}) for t in (
            "**Status:** DONE", "**Status:** BLOCKED — suite not DONE"))
        self.assertEqual(oi.reply_status(oi.final_text(out)), "BLOCKED")

    def test_final_text_keeps_trailing_prose_after_the_status_event(self):
        out = "\n".join(json.dumps(e) for e in (
            {"type": "text", "part": {"text": "intro"}},
            {"type": "text", "part": {"text": "**Status:** DONE"}},
            {"type": "text", "part": {"text": "Report written."}}))
        text = oi.final_text(out)
        self.assertIn("Report written.", text)
        self.assertIn("**Status:** DONE", text)
        self.assertNotIn("intro", text)
        self.assertEqual(oi.reply_status(text), "DONE")

    def test_final_text_later_status_wins(self):
        out = "\n".join(json.dumps(e) for e in (
            {"type": "text", "part": {"text": "**Status:** DONE"}},
            {"type": "text", "part": {"text": "**Status:** BLOCKED"}},
            {"type": "text", "part": {"text": "tail"}}))
        self.assertEqual(oi.reply_status(oi.final_text(out)), "BLOCKED")

    def test_repo_name_keeps_git_config_env(self):
        env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "x.y", "GIT_CONFIG_VALUE_0": "z"}
        with mock.patch.dict(os.environ, env), mock.patch.object(oi.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="https://example.com/o/r.git\n")
            self.assertEqual(oi.repo_name(pathlib.Path("/w")), "r")
        passed = run.call_args.kwargs["env"]
        for key in env:
            self.assertEqual(passed[key], env[key])

    def test_repo_name_strips_repo_location_env(self):
        with mock.patch.dict(os.environ, {v: "/x" for v in REPO_GIT_VARS}), mock.patch.object(oi.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="https://example.com/o/r.git\n")
            oi.repo_name(pathlib.Path("/w"))
        for key in REPO_GIT_VARS:
            self.assertNotIn(key, run.call_args.kwargs["env"])

    def test_render_prompt_empty_context_says_none(self):
        text = oi.render_prompt("## Context\n\n[CONTEXT]\n\n## Next", "3", pathlib.Path("/r/b.md"),
                                pathlib.Path("/r/r.md"), pathlib.Path("/w"), "")
        self.assertIn("## Context\n\nNone for this task.\n\n## Next", text)

    def test_render_prompt_fills_every_placeholder(self):
        text = oi.render_prompt("[TASK] [BRIEF_FILE] [REPORT_FILE] [DIRECTORY] [CONTEXT]", "3",
                                pathlib.Path("/r/b.md"), pathlib.Path("/r/r.md"), pathlib.Path("/w"), "ctx")
        self.assertEqual(text, "3 /r/b.md /r/r.md /w ctx")


class CleanupTest(StubCase):
    LEDGER = ("# SDD ledger\n\nOpenCode session: ses_1 (task 1)\nOpenCode session: ses_2 (task 2)\n"
              "OpenCode session deleted: ses_1\n")
    TWO = "OpenCode session: ses_1 (task 1)\nOpenCode session: ses_2 (task 2)\n"

    def ledger(self, text):
        (self.run_dir / "progress.md").write_text(text)
        return self.run_dir / "progress.md"

    def cleanup(self, *extra):
        return oi.main(["cleanup", "--run-dir", str(self.run_dir), *extra])

    def test_recorded_minus_deleted(self):
        self.assertEqual(oi.recorded_sessions(self.ledger(self.LEDGER)), ["ses_2"])

    def test_recorded_for_one_task(self):
        self.assertEqual(oi.recorded_sessions(self.ledger(self.TWO), "2"), ["ses_2"])

    def test_recorded_has_no_duplicates_and_empty_when_missing(self):
        ledger = self.ledger("OpenCode session: ses_1 (task 1)\nOpenCode session: ses_1 (task 1)\n")
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])
        self.assertEqual(oi.recorded_sessions(self.run_dir / "none.md"), [])

    def test_list_prints_undeleted_ids(self):
        self.ledger(self.LEDGER)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            self.assertEqual(oi.main(["list", "--run-dir", str(self.run_dir)]), 0)
        self.assertEqual(out.getvalue(), "ses_2\n")

    def test_relative_run_dir_is_a_usage_error(self):
        for mode in ("list", "cleanup"):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(oi.main([mode, "--run-dir", "run"]), 2)
        self.assertEqual(self.all_calls(), [])

    def test_cleanup_deletes_each_once_and_marks_ledger(self):
        ledger = self.ledger(self.TWO)
        self.assertEqual(self.cleanup(), 0)
        self.assertEqual([c["argv"] for c in self.all_calls()],
                         [["session", "delete", "ses_1", "--standalone"],
                          ["session", "delete", "ses_2", "--standalone"]])
        self.assertEqual(oi.recorded_sessions(ledger), [])

    def test_cleanup_runs_in_run_dir_with_pinned_env(self):
        self.ledger(self.TWO)
        self.cleanup()
        call = self.all_calls()[0]
        self.assertEqual(call["cwd"], str(self.run_dir))
        self.assertIn("OPENCODE_CONFIG_DIR", call["env"])

    def test_cleanup_for_one_task_leaves_the_others(self):
        ledger = self.ledger(self.TWO)
        self.cleanup("--task", "2")
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])

    def test_cleanup_twice_deletes_nothing_the_second_time(self):
        self.ledger("OpenCode session: ses_1 (task 1)\n")
        self.cleanup()
        self.cleanup()
        self.assertEqual(len(self.all_calls()), 1)

    def test_failed_delete_exits_4_and_stays_recorded(self):
        ledger = self.ledger("OpenCode session: ses_1 (task 1)\n")
        self.fake(exit_code=1)
        self.assertEqual(self.cleanup(), 4)
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])

    def test_one_failed_delete_does_not_stop_the_rest(self):
        ledger = self.ledger(self.TWO)
        self.fake(exit_code=1)
        self.assertEqual(self.cleanup(), 4)
        self.assertEqual(len(self.all_calls()), 2)
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1", "ses_2"])

    def test_missing_binary_exits_4(self):
        self.ledger("OpenCode session: ses_1 (task 1)\n")
        with mock.patch.dict(os.environ, {"PATH": str(self.run_dir)}):
            self.assertEqual(self.cleanup(), 4)

    def test_delete_that_times_out_exits_4_and_stays_recorded(self):
        ledger = self.ledger("OpenCode session: ses_1 (task 1)\n")
        timeout = subprocess.TimeoutExpired(["opencode"], oi.DELETE_WAIT)
        with mock.patch.object(oi, "_run_bounded", side_effect=timeout) as run, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.cleanup(), 4)
        run.assert_called_once_with(["opencode", "session", "delete", "ses_1", "--standalone"],
                                    self.run_dir, mock.ANY, oi.DELETE_WAIT)
        self.assertIn("cannot delete ses_1: timed out after 60s", err.getvalue())
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])

    def test_delete_timeout_kills_the_childs_descendants_and_deletes_the_rest(self):
        ledger = self.ledger(self.TWO)
        pid_file = self.hang_ses_1("delete")
        with mock.patch.object(oi, "DELETE_WAIT", 5.0), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.cleanup(), 4)
        self.assertIn("cannot delete ses_1: timed out after 5s", err.getvalue())
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])
        self.assertTrue(oi._wait_gone(int(pid_file.read_text()), 5))

    def test_run_bounded_lists_descendants_then_kills_the_child_then_them(self):
        real = subprocess.Popen
        for exc in (subprocess.TimeoutExpired(["opencode"], 1), KeyboardInterrupt()):
            with self.subTest(error=type(exc).__name__):
                events = []
                def spy(*a, **k):
                    proc = real(*a, **k)
                    kill = proc.kill
                    proc.kill = lambda: (events.append("kill"), kill())
                    proc.communicate = mock.Mock(side_effect=exc)
                    return proc
                with mock.patch.object(oi.subprocess, "Popen", spy), \
                        mock.patch.object(oi, "descendant_pids", side_effect=lambda pid: events.append("list") or [7, 8]), \
                        mock.patch.object(oi, "kill_descendants", side_effect=lambda pids: events.append(tuple(pids))), \
                        self.assertRaises(type(exc)):
                    oi._run_bounded(["sleep", "10"], self.run_dir, dict(os.environ), 1)
                self.assertEqual(events, ["list", "kill", (7, 8)])

    def test_delete_with_non_utf8_output_goes_by_its_exit_code(self):
        ledger = self.ledger(self.TWO)
        (self.bin / "opencode").write_text("#!/bin/sh\nprintf '\\377' >&2\n[ \"$3\" != ses_1 ]\n")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.cleanup(), 4)
        replaced = io.TextIOWrapper(io.BytesIO(b"\xff"), errors="replace").read()
        self.assertIn(f"cannot delete ses_1: {replaced}", err.getvalue())
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])

    def test_run_bounded_kills_the_child_when_the_listing_is_interrupted(self):
        real, procs = subprocess.Popen, []
        def spy(*a, **k):
            procs.append(real(*a, **k))
            return procs[-1]
        with mock.patch.object(oi.subprocess, "Popen", spy), \
                mock.patch.object(oi, "descendant_pids", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            oi._run_bounded(["sleep", "3"], self.run_dir, dict(os.environ), 0.1)
        self.assertEqual(procs[0].wait(), -signal.SIGKILL)

    def test_run_bounded_lists_no_descendants_of_a_reaped_child(self):
        real = subprocess.Popen
        def spy(*a, **k):
            proc = real(*a, **k)
            def reap_then_interrupt(timeout):
                proc.wait()
                raise KeyboardInterrupt
            proc.communicate = reap_then_interrupt
            return proc
        with mock.patch.object(oi.subprocess, "Popen", spy), \
                mock.patch.object(oi, "descendant_pids", return_value=[]) as descendants, \
                self.assertRaises(KeyboardInterrupt):
            oi._run_bounded(["true"], self.run_dir, dict(os.environ), 1)
        descendants.assert_not_called()

    def test_deleted_line_follows_a_ledger_without_trailing_newline(self):
        ledger = self.ledger("OpenCode session: ses_1 (task 1)")
        self.cleanup()
        self.assertEqual(ledger.read_text(),
                         "OpenCode session: ses_1 (task 1)\nOpenCode session deleted: ses_1\n")

    def test_session_not_found_counts_as_deleted(self):
        ledger = self.ledger("OpenCode session: ses_1 (task 1)\n")
        (self.bin / "fake.json").write_text(json.dumps(
            {"run_stdout": ["Session not found: ses_1"], "export": {}, "exit_code": 1}))
        self.assertEqual(self.cleanup(), 0)
        self.assertEqual(oi.recorded_sessions(ledger), [])

    def test_ledger_write_failure_exits_4_and_is_not_a_delete_failure(self):
        self.ledger("OpenCode session: ses_1 (task 1)\n")
        with mock.patch.object(oi, "_append_line", side_effect=OSError("disk full")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(self.cleanup(), 4)
        self.assertIn("ledger", err.getvalue())
        self.assertNotIn("cannot delete", err.getvalue())

    def test_task_with_whitespace_exits_2(self):
        self.ledger(self.TWO)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.cleanup("--task", "1 2"), 2)
            self.assertEqual(self.run_main(task="1 2")[0], 2)
            self.assertEqual(self.cleanup("--task", ""), 2)
            self.assertEqual(self.run_main(task="")[0], 2)
        self.assertEqual(self.all_calls(), [])

    def test_missing_run_dir_exits_2(self):
        for mode in ("list", "cleanup"):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(oi.main([mode, "--run-dir", str(self.run_dir / "typo")]), 2)

    def test_no_ledger_is_a_clean_noop(self):
        self.assertEqual(self.cleanup(), 0)
        self.assertEqual(self.all_calls(), [])


SLEEPER = "#!/usr/bin/env python3\nimport signal, sys, time\n{ignore}print('ready', flush=True)\ntime.sleep(60)\n"


class PidCleanupTest(StubCase):
    def ledger(self, text):
        (self.run_dir / "progress.md").write_text(text)
        return self.run_dir / "progress.md"

    def cleanup(self, *extra):
        return oi.main(["cleanup", "--run-dir", str(self.run_dir), *extra])

    def sleeper(self, ignore_term=False):
        script = self.run_dir / "sleepers" / "opencode"
        script.parent.mkdir(exist_ok=True)
        script.write_text(SLEEPER.format(ignore="signal.signal(signal.SIGTERM, signal.SIG_IGN)\n" if ignore_term else ""))
        script.chmod(0o755)
        proc = subprocess.Popen([str(script), "run", "--standalone"], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        self.addCleanup(proc.stdout.close)
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        threading.Thread(target=proc.wait, daemon=True).start()
        return proc

    def test_recorded_pids_minus_ended_and_per_task(self):
        ledger = self.ledger("OpenCode pid: 11 (task 1)\nOpenCode pid: 22 (task 2)\nOpenCode pid: 11 (task 1)\n"
                             "OpenCode pid: 33 (task 2)\nOpenCode pid ended: 33\n"
                             "OpenCode pid: 44 (task 1)\nOpenCode pid ended: 44\nOpenCode pid: 44 (task 2)\n")
        self.assertEqual(oi.recorded_pids(ledger), [11, 22, 44])
        self.assertEqual(oi.recorded_pids(ledger, "2"), [22, 44])
        self.assertEqual(oi.recorded_pids(ledger, "1"), [11])
        self.assertEqual(oi.recorded_pids(self.run_dir / "none.md"), [])

    def test_recorded_pid_tasks_reads_each_pids_last_start_line(self):
        ledger = self.ledger("OpenCode pid: 11 (task 1)\nOpenCode pid: 22 (task 2)\nOpenCode pid: 11 (task 3)\n")
        self.assertEqual(oi.recorded_pid_tasks(ledger), {11: "3", 22: "2"})
        self.assertEqual(oi.recorded_pid_tasks(self.run_dir / "none.md"), {})

    def test_stop_failure_keeps_that_tasks_sessions_and_deletes_the_rest(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\nOpenCode session: ses_1 (task 1)\n"
                             "OpenCode pid: 5353 (task 2)\nOpenCode session: ses_2 (task 2)\n")
        err = io.StringIO()
        with mock.patch.object(oi, "stop_pid", side_effect=lambda pid: pid != 4242), contextlib.redirect_stderr(err):
            self.assertEqual(self.cleanup(), 7)
        deletes = [call["argv"][2] for call in self.all_calls() if call["argv"][:2] == ["session", "delete"]]
        self.assertEqual(deletes, ["ses_2"])
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1"])
        self.assertIn("kept ses_1: task 1 still has a running pid", err.getvalue())

    def test_task_cleanup_keeps_its_sessions_when_its_pid_is_not_stopped(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\nOpenCode session: ses_1 (task 1)\n"
                             "OpenCode session: ses_2 (task 2)\n")
        with mock.patch.object(oi, "stop_pid", return_value=False), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.cleanup("--task", "1"), 7)
        self.assertEqual([call for call in self.all_calls() if call["argv"][:2] == ["session", "delete"]], [])
        self.assertEqual(oi.recorded_sessions(ledger), ["ses_1", "ses_2"])

    def test_is_opencode_run(self):
        sandboxed = "/usr/bin/sandbox-exec -p (version 1)(allow default) opencode run --standalone x"
        self.assertTrue(oi.is_opencode_run(sandboxed))
        for yes in ("/usr/local/bin/opencode run --standalone x", "node /x/bin/opencode run -m m",
                    "/usr/bin/python3 /t/opencode run"):
            self.assertTrue(oi.is_opencode_run(yes), yes)
        for no in ("opencode session delete ses_1", "opencode session run x", "vim run", "/x/opencode-run run",
                   "run opencode", ""):
            self.assertFalse(oi.is_opencode_run(no), no)

    def test_cleanup_kills_live_run_then_marks_it_ended(self):
        proc = self.sleeper()
        ledger = self.ledger(f"OpenCode pid: {proc.pid} (task 1)\n")
        self.assertEqual(self.cleanup(), 0)
        proc.wait(timeout=5)
        self.assertEqual(proc.returncode, -signal.SIGTERM)
        self.assertIn(f"OpenCode pid ended: {proc.pid}", ledger.read_text())
        self.assertEqual(oi.recorded_pids(ledger), [])

    def test_cleanup_sigkills_a_run_that_ignores_term(self):
        proc = self.sleeper(ignore_term=True)
        self.ledger(f"OpenCode pid: {proc.pid} (task 1)\n")
        with mock.patch.object(oi, "TERM_WAIT", 0.3):
            self.assertEqual(self.cleanup(), 0)
        proc.wait(timeout=5)
        self.assertEqual(proc.returncode, -signal.SIGKILL)

    def test_dead_pid_is_marked_ended_with_no_signal(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\n")
        with mock.patch.object(oi, "_alive", return_value=False), mock.patch.object(oi.os, "kill") as kill:
            self.assertEqual(self.cleanup(), 0)
        kill.assert_not_called()
        self.assertIn("OpenCode pid ended: 4242", ledger.read_text())

    def test_reused_pid_gets_no_signal(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\n")
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "_pid_command", return_value="/usr/bin/vim notes.md"), \
                mock.patch.object(oi.os, "kill") as kill:
            self.assertEqual(self.cleanup(), 0)
        kill.assert_not_called()
        self.assertIn("OpenCode pid ended: 4242", ledger.read_text())

    def test_ps_failure_exits_7_and_keeps_the_pid(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\n")
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "_pid_command", return_value=None), \
                mock.patch.object(oi.os, "kill") as kill, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.cleanup(), 7)
        kill.assert_not_called()
        self.assertEqual(oi.recorded_pids(ledger), [4242])

    def test_pid_gone_before_ps_counts_as_ended(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\n")
        with mock.patch.object(oi, "_alive", side_effect=[True, False]), \
                mock.patch.object(oi, "_pid_command", return_value=None), mock.patch.object(oi.os, "kill") as kill:
            self.assertEqual(self.cleanup(), 0)
        kill.assert_not_called()
        self.assertEqual(oi.recorded_pids(ledger), [])

    def test_permission_error_on_kill_exits_7(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\n")
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "is_caller_ancestor", return_value=False), \
                mock.patch.object(oi, "_pid_command", return_value="/bin/opencode run x"), \
                mock.patch.object(oi, "descendant_pids", return_value=[]), \
                mock.patch.object(oi.os, "kill", side_effect=PermissionError), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.cleanup(), 7)
        self.assertEqual(oi.recorded_pids(ledger), [4242])

    def test_survivor_exits_7_and_keeps_the_pid(self):
        ledger = self.ledger("OpenCode pid: 4242 (task 1)\n")
        err = io.StringIO()
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "is_caller_ancestor", return_value=False), \
                mock.patch.object(oi, "_pid_command", return_value="/bin/opencode run x"), \
                mock.patch.object(oi, "descendant_pids", return_value=[]), \
                mock.patch.object(oi.os, "kill") as kill, mock.patch.object(oi, "TERM_WAIT", 0), \
                mock.patch.object(oi, "KILL_WAIT", 0), contextlib.redirect_stderr(err):
            self.assertEqual(self.cleanup(), 7)
        self.assertEqual([c.args for c in kill.call_args_list], [(4242, signal.SIGTERM), (4242, signal.SIGKILL)])
        self.assertIn("4242", err.getvalue())
        self.assertEqual(oi.recorded_pids(ledger), [4242])

    def test_stop_failure_exits_7_even_when_a_session_delete_fails(self):
        self.ledger("OpenCode pid: 4242 (task 1)\nOpenCode session: ses_1 (task 2)\n")
        self.fake(exit_code=1)
        err = io.StringIO()
        with mock.patch.object(oi, "stop_pid", return_value=False), contextlib.redirect_stderr(err):
            self.assertEqual(self.cleanup(), 7)
        self.assertIn("cannot delete ses_1:", err.getvalue())

    def test_ended_line_write_failure_stays_exit_4(self):
        self.ledger("OpenCode pid: 4242 (task 1)\n")
        real = oi._append_line

        def append(progress, existing, line):
            if line.startswith("OpenCode pid ended:"):
                raise OSError("disk full")
            return real(progress, existing, line)

        with mock.patch.object(oi, "stop_pid", return_value=True), mock.patch.object(oi, "_append_line", append), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.cleanup(), 4)

    def test_pids_stop_before_sessions_are_deleted(self):
        self.ledger("OpenCode pid: 4242 (task 1)\nOpenCode session: ses_1 (task 1)\n")
        seen = []
        with mock.patch.object(oi, "stop_pid", side_effect=lambda pid: seen.append(len(self.all_calls())) or True):
            self.assertEqual(self.cleanup(), 0)
        self.assertEqual(seen, [0])
        self.assertEqual(len(self.all_calls()), 1)

    def test_task_filter_leaves_other_pids(self):
        ledger = self.ledger("OpenCode pid: 11 (task 1)\nOpenCode pid: 22 (task 2)\n")
        with mock.patch.object(oi, "_alive", return_value=False):
            self.cleanup("--task", "2")
        self.assertEqual(oi.recorded_pids(ledger), [11])

    def test_stop_pid_kills_descendants_right_after_sigterm(self):
        events = []
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "is_caller_ancestor", return_value=False), \
                mock.patch.object(oi, "_pid_command", return_value="/bin/opencode run x"), \
                mock.patch.object(oi, "descendant_pids", side_effect=lambda pid: events.append("descendants") or [7, 8]), \
                mock.patch.object(oi.os, "kill", side_effect=lambda pid, sig: events.append(sig)), \
                mock.patch.object(oi, "kill_descendants", side_effect=lambda pids: events.append(tuple(pids))), \
                mock.patch.object(oi, "_wait_gone", side_effect=lambda pid, seconds: events.append("wait") or True):
            self.assertTrue(oi.stop_pid(4242))
        self.assertEqual(events, ["descendants", signal.SIGTERM, (7, 8), "wait"])

    def test_stop_pid_kills_descendants_when_the_pid_is_gone_at_sigterm(self):
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "is_caller_ancestor", return_value=False), \
                mock.patch.object(oi, "_pid_command", return_value="/bin/opencode run x"), \
                mock.patch.object(oi, "descendant_pids", return_value=[7, 8]), \
                mock.patch.object(oi.os, "kill", side_effect=ProcessLookupError), \
                mock.patch.object(oi, "kill_descendants") as kill_descendants:
            self.assertTrue(oi.stop_pid(4242))
        kill_descendants.assert_called_once_with([7, 8])

    def test_stop_pid_kills_no_descendants_when_sigterm_is_denied(self):
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "is_caller_ancestor", return_value=False), \
                mock.patch.object(oi, "_pid_command", return_value="/bin/opencode run x"), \
                mock.patch.object(oi, "descendant_pids", return_value=[7, 8]), \
                mock.patch.object(oi.os, "kill", side_effect=PermissionError), \
                mock.patch.object(oi, "kill_descendants") as kill_descendants, \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertFalse(oi.stop_pid(4242))
        kill_descendants.assert_not_called()

    def test_stop_pid_leaves_descendants_of_a_non_opencode_pid(self):
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "_pid_command", return_value="/usr/bin/vim notes.md"), \
                mock.patch.object(oi, "descendant_pids") as descendants, \
                mock.patch.object(oi, "kill_descendants") as kill_descendants, \
                mock.patch.object(oi.os, "kill") as kill:
            self.assertTrue(oi.stop_pid(4242))
        descendants.assert_not_called()
        kill_descendants.assert_not_called()
        kill.assert_not_called()

    def test_stop_pid_refuses_an_ancestor_of_the_caller(self):
        err = io.StringIO()
        with mock.patch.object(oi, "_alive", return_value=True), \
                mock.patch.object(oi, "_pid_command", return_value="/bin/opencode run x"), \
                mock.patch.object(oi, "is_caller_ancestor", return_value=True), \
                mock.patch.object(oi, "descendant_pids") as descendants, \
                mock.patch.object(oi, "kill_descendants") as kill_descendants, \
                mock.patch.object(oi.os, "kill") as kill, contextlib.redirect_stderr(err):
            self.assertFalse(oi.stop_pid(4242))
        descendants.assert_not_called()
        kill_descendants.assert_not_called()
        kill.assert_not_called()
        self.assertEqual(err.getvalue(), "cannot stop pid 4242: it is an ancestor of this process\n")


class StatusTest(unittest.TestCase):
    def setUp(self):
        self.dir = pathlib.Path(os.path.realpath(tempfile.mkdtemp()))
        self.addCleanup(subprocess.run, ["rm", "-rf", str(self.dir)])

    def status(self, text, name="report.md"):
        path = self.dir / name
        if text is not None:
            path.write_text(text)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = oi.main(["status", "--report", str(path)])
        return code, out.getvalue(), err.getvalue()

    def test_status_prints_the_last_token(self):
        for text, token in (("Work\n**Status:** BLOCKED\n", "BLOCKED"),
                            ("**Status:** DONE\nfix report\n**Status:** NEEDS_CONTEXT\n", "NEEDS_CONTEXT"),
                            ("- `**Status:** DONE_WITH_CONCERNS`\n", "DONE_WITH_CONCERNS")):
            with self.subTest(text=text):
                self.assertEqual(self.status(text)[:2], (0, token + "\n"))

    def test_status_without_a_counting_line_exits_1(self):
        for text in ("**Status:** BLOCKED\n**Status:** DONE | BLOCKED\n", "**Status:** <token>\n",
                     "| Status | **Status:** DONE |\n", "no status here\n"):
            with self.subTest(text=text):
                self.assertEqual(self.status(text)[:2], (1, ""))

    def test_status_path_errors_exit_2(self):
        code, out, err = self.status(None, "missing.md")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--report does not exist", err)
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(oi.main(["status", "--report", "report.md"]), 2)
        self.assertIn("--report must be absolute", err.getvalue())

    def test_status_unreadable_report_exits_6(self):
        (self.dir / "report.md").write_bytes(b"**Status:** BLOCKED\n\xff\xfe\n")
        code, out, err = self.status(None)
        self.assertEqual((code, out), (6, ""))
        self.assertIn("cannot read --report", err)
        self.assertNotIn("Traceback", err)

    @unittest.skipIf(getattr(os, "geteuid", lambda: -1)() == 0, "root reads any directory")
    def test_status_report_under_an_unsearchable_directory_exits_6(self):
        locked = self.dir / "locked"
        locked.mkdir()
        (locked / "report.md").write_text("**Status:** DONE\n")
        self.addCleanup(locked.chmod, 0o755)
        locked.chmod(0)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = oi.main(["status", "--report", str(locked / "report.md")])
        self.assertEqual((code, out.getvalue()), (6, ""))
        self.assertIn("cannot read --report", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_status_directory_or_file_parent_exits_2(self):
        (self.dir / "adir").mkdir()
        code, out, err = self.status(None, "adir")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--report is a directory", err)
        (self.dir / "f.md").write_text("x\n")
        code, out, err = self.status(None, "f.md/report.md")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--report does not exist", err)


READING_STUB = """#!/usr/bin/env python3
import json, sys
if sys.argv[1:3] == ["session", "export"]:
    model = {"providerID": "opencode-go", "id": "deepseek-v4.1-flash", "variant": "high"}
    print(json.dumps({"messages": [{"type": "assistant", "model": model}]}))
else:
    try:
        text = open(".env").read()
    except OSError:
        text = "denied"
    print(json.dumps({"type": "step_start", "sessionID": "ses_1"}))
    print(json.dumps({"type": "text", "sessionID": "ses_1", "part": {"text": "**Status:** DONE " + text}}))
"""


class GuardTest(StubCase):
    def setUp(self):
        super().setUp()
        self.guard_patch.stop()
        self.addCleanup(self.guard_patch.start)
        self.tl_home = self.run_dir / "tl-home"
        self.tl_home.mkdir()
        env = mock.patch.dict(os.environ, {"TL_RELAY_HOME": str(self.tl_home), "HOME": str(self.run_dir / "home-dir")})
        env.start()
        self.addCleanup(env.stop)
        (self.run_dir / "home-dir").mkdir()

    def enable(self, check=None):
        for name, value in (("supported", True), ("self_check", None)):
            patcher = mock.patch.object(oi.secret_guard, name,
                                        **({"return_value": value} if name == "supported" else
                                           {"side_effect": check} if check else {"return_value": None}))
            patcher.start()
            self.addCleanup(patcher.stop)

    def track(self, name):
        (self.worktree / name).write_text("MARKER_ENV\n")
        subprocess.run(["git", "-C", str(self.worktree), "add", "-f", name], check=True, env=clean_git_env())

    def ledger_text(self):
        path = self.run_dir / "progress.md"
        return path.read_text() if path.exists() else ""

    def test_tracked_protected_file_exits_8(self):
        self.enable()
        self.track(".env.test")
        code, _ = self.run_main()
        self.assertEqual(code, 8)
        self.assertIn("tracked protected file: .env.test", self.err)
        self.assertEqual(self.all_calls(), [])
        self.assertNotIn("OpenCode pid", self.ledger_text())

    def close(self, name):
        path = self.worktree / name
        path.parent.mkdir(exist_ok=True)
        self.track(name)
        path.chmod(0)
        self.addCleanup(lambda: path.exists() and path.chmod(0o600))

    def test_closed_npmrc_exits_10(self):
        self.enable()
        self.close(".npmrc")
        self.close("sub/.npmrc")
        code, _ = self.run_main()
        self.assertEqual(code, 10)
        self.assertIn("cannot read .npmrc: the secret guard keeps it closed\n", self.err)
        self.assertIn("cannot read sub/.npmrc: the secret guard keeps it closed\n", self.err)
        self.assertIn("Put the worktree path in the Bash command, as in: W=<worktree> bash <script>\n", self.err)
        self.assertIn("If the path is already there, .npmrc may hold a credential.\n", self.err)
        self.assertEqual(self.all_calls(), [])
        self.assertNotIn("OpenCode pid", self.ledger_text())

    def test_readable_npmrc_with_a_credential_exits_8(self):
        self.enable()
        self.track(".npmrc")
        (self.worktree / ".npmrc").write_text("//example.invalid/:_auth" + "Token=abc123\n")
        self.assertEqual(self.run_main()[0], 8)
        self.assertIn("tracked protected file: .npmrc", self.err)

    def test_closed_npmrc_beside_a_key_file_exits_8(self):
        self.enable()
        self.close(".npmrc")
        self.track("server.key")
        self.assertEqual(self.run_main()[0], 8)
        self.assertIn("tracked protected file: server.key", self.err)

    def test_deleted_npmrc_exits_8(self):
        self.enable()
        self.track(".npmrc")
        (self.worktree / ".npmrc").unlink()
        self.assertEqual(self.run_main()[0], 8)

    def test_committed_env_does_not_stop_the_run(self):
        self.enable()
        self.track(".env.test")
        subprocess.run(["git", "-C", str(self.worktree), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "-q", "-m", "x"], check=True, env=clean_git_env())
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.secret_guard, "wrap", side_effect=lambda cmd, profile: list(cmd)):
            self.assertEqual(self.run_main()[0], 0)

    def test_untracked_env_does_not_stop_the_run(self):
        self.enable()
        (self.worktree / ".env").write_text("MARKER_ENV\n")
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.secret_guard, "wrap", side_effect=lambda cmd, profile: list(cmd)):
            self.assertEqual(self.run_main()[0], 0)

    def test_broken_guard_exits_9(self):
        self.enable(check=oi.secret_guard.GuardError("sandbox is not active"))
        self.assertEqual(self.run_main()[0], 9)
        self.assertTrue(self.err.startswith("secret guard: sandbox is not active"))
        self.assertEqual(self.all_calls(), [])
        self.assertNotIn("OpenCode pid", self.ledger_text())

    def test_bad_settings_exit_9(self):
        self.enable()
        (self.tl_home / "secret-guard.json").write_text("{")
        self.assertEqual(self.run_main()[0], 9)
        self.assertTrue(self.err.startswith("secret guard: "))
        self.assertEqual(self.all_calls(), [])

    def test_run_is_wrapped(self):
        self.enable()
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.secret_guard, "wrap", side_effect=lambda cmd, profile: list(cmd)) as wrap:
            self.assertEqual(self.run_main()[0], 0)
        wrap.assert_called_once()
        self.assertEqual(wrap.call_args[0][0][:3], ["opencode", "run", "--standalone"])

    def test_npm_user_config_is_empty(self):
        self.enable()
        self.fake(reply="**Status:** DONE")
        captured = {}
        real = subprocess.Popen

        def spy(cmd, **kwargs):
            if "run" in cmd[:2]:
                captured["env"] = kwargs["env"]
            return real(cmd, **kwargs)

        with mock.patch.object(oi.secret_guard, "wrap", side_effect=lambda cmd, profile: list(cmd)), \
                mock.patch.object(oi.subprocess, "Popen", side_effect=spy):
            self.assertEqual(self.run_main()[0], 0)
        self.assertEqual(captured["env"]["npm_config_userconfig"], "/dev/null")

    def test_unsupported_platform_runs_with_a_notice(self):
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.secret_guard, "supported", return_value=False), \
                mock.patch.object(oi.sys, "platform", "linux"):
            self.assertEqual(self.run_main()[0], 0)
        self.assertIn("secret guard: not available on this platform", self.err)

    def test_macos_without_the_sandbox_program_exits_9(self):
        with mock.patch.object(oi.secret_guard, "supported", return_value=False), \
                mock.patch.object(oi.sys, "platform", "darwin"):
            self.assertEqual(self.run_main()[0], 9)
        self.assertTrue(self.err.startswith("secret guard: "))
        self.assertEqual(self.all_calls(), [])

    def test_settings_of_the_default_home_count(self):
        self.enable()
        default = self.run_dir / "home-dir" / ".tl-relay"
        default.mkdir()
        (default / "secret-guard.json").write_text("{")
        with mock.patch.dict(os.environ):
            del os.environ["TL_RELAY_HOME"]
            self.assertEqual(self.run_main()[0], 9)
        self.assertIn("secret-guard.json", self.err)

    def test_profile_closes_the_settings_file_for_writing(self):
        self.enable()
        self.fake(reply="**Status:** DONE")
        with mock.patch.object(oi.secret_guard, "wrap", side_effect=lambda cmd, profile: list(cmd)) as wrap:
            self.assertEqual(self.run_main()[0], 0)
        settings = oi.secret_guard.real_path(str(self.tl_home / "secret-guard.json"))
        self.assertTrue(wrap.call_args[0][1].endswith(
            "(deny file-write* file-write-unlink file-link " + oi.secret_guard._filter("literal", settings) + ")"))

    @unittest.skipUnless(sys.platform == "darwin", "needs sandbox-exec")
    def test_stub_cannot_read_a_protected_file(self):
        (self.worktree / ".env").write_text("MARKER_ENV\n")
        stub = self.bin / "opencode"
        stub.write_text(READING_STUB)
        with mock.patch.object(oi.secret_guard, "temp_roots", return_value=[]):
            code, out = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("**Status:** DONE", out)
        self.assertNotIn("MARKER_ENV", out)

    @unittest.skipUnless(sys.platform == "darwin", "needs sandbox-exec")
    def test_sandboxed_pid_is_found_by_cleanup(self):
        script = self.run_dir / "sleepers" / "opencode"
        script.parent.mkdir()
        script.write_text(SLEEPER.format(ignore=""))
        script.chmod(0o755)
        proc = subprocess.Popen(oi.secret_guard.wrap([str(script), "run", "--standalone"],
                                                     "(version 1)(allow default)"), stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: proc.poll() is None and proc.kill())
        self.addCleanup(proc.stdout.close)
        self.assertEqual(proc.stdout.readline().strip(), "ready")
        self.assertTrue(oi.is_opencode_run(oi._pid_command(proc.pid)))


if __name__ == "__main__":
    unittest.main()
