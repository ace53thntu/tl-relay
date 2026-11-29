import importlib.util, os, pathlib, tempfile, unittest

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

    def test_external_directory_allows_only_brief_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            real = os.path.realpath(d)
            link = pathlib.Path(d) / "link"
            link.symlink_to(real)
            brief, report = link / "task-2-brief.md", link / "task-2-report.md"
            ext = oi.build_config(MODEL, brief, report)["permission"]["external_directory"]
            self.assertEqual(ext, {"*": "deny", f"{real}/*": "allow"})
            self.assertEqual(list(ext)[0], "*")
            other = pathlib.Path(real) / "sub"
            other.mkdir()
            ext = oi.build_config(MODEL, brief, other / "r.md")["permission"]["external_directory"]
            self.assertEqual(ext, {"*": "deny", f"{real}/*": "allow", f"{os.path.realpath(other)}/*": "allow"})
            self.assertEqual(list(ext)[0], "*")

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


if __name__ == "__main__":
    unittest.main()
