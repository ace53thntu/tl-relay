import importlib.util, os, pathlib, subprocess, tempfile, unittest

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


class RepoTest(unittest.TestCase):
    def repo(self, url):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ["rm", "-rf", str(d)])
        subprocess.run(["git", "init", "-q", str(d)], check=True)
        if url:
            subprocess.run(["git", "-C", str(d), "remote", "add", "origin", url], check=True)
        return d

    def test_repo_name_from_https_and_scp_urls(self):
        self.assertEqual(oi.repo_name(self.repo("https://example.com/owner/tl-relay.git")), "tl-relay")
        self.assertEqual(oi.repo_name(self.repo("git@example.com:owner/tl-relay.git")), "tl-relay")
        self.assertEqual(oi.repo_name(self.repo("https://example.com/owner/tl-relay")), "tl-relay")

    def test_repo_name_without_origin_raises(self):
        with self.assertRaises(ValueError):
            oi.repo_name(self.repo(None))

    def test_allowed_needs_exact_allowlist_and_affects(self):
        self.assertTrue(oi.repo_allowed("tl-relay", ["tl-relay"], ["tl-relay"]))
        self.assertFalse(oi.repo_allowed("tl-relay", ["tl-relay"], ["other"]))
        self.assertFalse(oi.repo_allowed("tl-relay", [], ["tl-relay"]))
        self.assertFalse(oi.repo_allowed("tl-relay-fork", ["tl-relay"], ["tl-relay-fork"]))


if __name__ == "__main__":
    unittest.main()
