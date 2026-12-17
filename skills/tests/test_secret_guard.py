import importlib.util, json, os, pathlib, subprocess, tempfile, unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "run-plan" / "scripts" / "secret_guard.py"
spec = importlib.util.spec_from_file_location("secret_guard", SCRIPT)
sg = importlib.util.module_from_spec(spec); spec.loader.exec_module(sg)
HOME = "/home-dir"
EMPTY = sg.Settings((), {})
PLACEHOLDER = "${NPM_" + "TOKEN}"


def git(root, *args, check=True):
    env = {key: value for key, value in os.environ.items() if key not in sg.REPO_GIT_VARS}
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                          check=check, capture_output=True, text=True, env=env).stdout


def npmrc_line(key, value):
    return "//example.invalid/:" + key + "=" + value + "\n"


class ClassifyTest(unittest.TestCase):
    def test_protected_names(self):
        for path in ("/work/app/.env", "/work/app/.env.stage", "/work/app/.ENV", "/work/app/server.key",
                     "/work/app/ca.pem", "/work/app/AuthKey.p8", "/work/app/dist.p12", "/work/app/a.jks",
                     "/work/app/release.keystore", "/work/app/.npmrc", "/home-dir/.npmrc",
                     "/home-dir/.ssh/id_ed25519", "/home-dir/.aws/credentials", "/home-dir/.netrc",
                     "/home-dir/.docker/config.json", "/home-dir/.config/gh/hosts.yml"):
            self.assertTrue(sg.is_protected(path, HOME), path)

    def test_readable_names(self):
        for path in ("/work/app/.env.example", "/work/app/.env.stage.example", "/work/app/.env.sample",
                     "/work/app/.env.snapshot.template", "/etc/ssl/cert.pem", "/work/app/cacert.pem",
                     "/work/app/global-bundle.pem", "/work/app/debug.keystore", "/work/app/debug-key.keystore",
                     "/home-dir/.ssh/config", "/home-dir/.ssh/known_hosts", "/home-dir/.ssh/id.pub",
                     "/work/app/node_modules/p/test.key", "/work/app/node_modules/p/test.pem",
                     "/work/app/environment.ts", "/work/app/keys.md"):
            self.assertFalse(sg.is_protected(path, HOME), path)

    def test_node_modules_does_not_open_env_files(self):
        self.assertTrue(sg.is_protected("/work/app/node_modules/p/.env", HOME))

    def test_stores_open_pem_and_key_only(self):
        for store in ("/.pnpm-store/", "/pnpm/store/", "/.yarn/", "/.npm/"):
            self.assertFalse(sg.is_protected("/home-dir" + store + "v3/x.pem", HOME), store)
            self.assertFalse(sg.is_protected("/home-dir" + store + "v3/x.key", HOME), store)
            self.assertTrue(sg.is_protected("/home-dir" + store + "v3/.env", HOME), store)


class NpmrcTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, text):
        path = os.path.join(self.tmp.name, ".npmrc")
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_npmrc_is_safe(self):
        self.assertTrue(sg.npmrc_is_safe(self.write("registry=https://example.invalid/\n")))
        self.assertTrue(sg.npmrc_is_safe(self.write("")))
        self.assertTrue(sg.npmrc_is_safe(self.write(npmrc_line("_auth" + "Token", PLACEHOLDER))))
        self.assertTrue(sg.npmrc_is_safe(self.write(npmrc_line("_auth" + "Token", '"' + PLACEHOLDER + '"'))))
        for key in ("_auth" + "Token", "_auth", "_pass" + "word"):
            self.assertFalse(sg.npmrc_is_safe(self.write(npmrc_line(key, "abc123"))), key)
        self.assertFalse(sg.npmrc_is_safe(self.write(npmrc_line("_pass" + "word", '"abc123"'))))
        self.assertFalse(sg.npmrc_is_safe(self.write(npmrc_line("_auth" + "Token", PLACEHOLDER + "abc"))))
        self.assertFalse(sg.npmrc_is_safe(os.path.join(self.tmp.name, "missing", ".npmrc")))

    def test_npmrc_commented_and_quoted_keys_count(self):
        for prefix in ("; ", "# ", ";", "#"):
            self.assertFalse(sg.npmrc_is_safe(self.write(prefix + npmrc_line("_auth" + "Token", "abc123"))), prefix)
        self.assertFalse(sg.npmrc_is_safe(self.write('//example.invalid/:"_auth' + 'Token"=abc123\n')))
        self.assertFalse(sg.npmrc_is_safe(self.write("//example.invalid/:'_pass" + "word'=abc123\n")))

    def test_npmrc_single_quoted_placeholder_is_safe(self):
        self.assertTrue(sg.npmrc_is_safe(self.write(npmrc_line("_auth" + "Token", "'" + PLACEHOLDER + "'"))))
        self.assertFalse(sg.npmrc_is_safe(self.write(npmrc_line("_auth" + "Token", "'" + PLACEHOLDER + '"'))))

    def test_npmrc_url_credentials(self):
        literal = "abc" + "123"
        for user in (literal, "user:" + literal, "user:" + PLACEHOLDER, PLACEHOLDER + ":" + literal,
                     PLACEHOLDER + literal, PLACEHOLDER + "@" + literal, literal + ":"):
            self.assertFalse(sg.npmrc_is_safe(self.write("registry=https://" + user + "@example.invalid/\n")), user)
        for user in (PLACEHOLDER, PLACEHOLDER + ":" + PLACEHOLDER):
            self.assertTrue(sg.npmrc_is_safe(self.write("registry=https://" + user + "@example.invalid/\n")), user)
        for url in ("https://example.invalid:8080/p", "https://example.invalid/@scope/p"):
            self.assertTrue(sg.npmrc_is_safe(self.write("registry=" + url + "\n")), url)

    def test_npmrc_key_that_only_ends_like_a_credential_is_safe(self):
        self.assertTrue(sg.npmrc_is_safe(self.write("always" + "_auth=true\n")))

    def test_npmrc_inline_private_key_is_unsafe(self):
        self.assertFalse(sg.npmrc_is_safe(self.write('key="-----' + 'BEGIN PRIVATE KEY-----\\nMARKER"\n')))


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        git(self.root, "init", "-q")
        git(self.root, "remote", "add", "origin", "git@example.invalid:x/app.git")

    def put(self, rel, text="MARKER\n"):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def track(self, *rels):
        git(self.root, "add", "-f", *rels)

    def test_git_root(self):
        self.put("a/b/f.txt")
        self.assertEqual(sg.git_root(os.path.join(self.root, "a", "b")), self.root)
        self.assertEqual(sg.git_root(os.path.join(self.root, "a", "b", "f.txt")), self.root)
        self.assertIsNone(sg.git_root("/nonexistent-dir"))

    def test_readable_files_lists_safe_npmrc_only(self):
        self.put(".npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.put("packages/a/.npmrc", npmrc_line("_auth" + "Token", "abc123"))
        self.track(".npmrc", "packages/a/.npmrc")
        self.assertEqual(sg.readable_files([self.root], HOME, EMPTY), [os.path.join(self.root, ".npmrc")])

    def test_ordinary_tracked_files_are_skipped_before_realpath(self):
        self.put("notes.md")
        self.put("src/index.ts")
        self.put(".env.example")
        self.put("packages/a/.npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.track("notes.md", "src/index.ts", ".env.example", "packages/a/.npmrc")
        safe = os.path.join(self.root, "packages", "a", ".npmrc")
        with mock.patch.object(sg.os.path, "realpath", wraps=os.path.realpath) as realpath:
            self.assertEqual(sg.readable_files([self.root], HOME, EMPTY), [safe])
        self.assertEqual({call.args[0] for call in realpath.call_args_list}, {self.root, safe})

    def test_untracked_root_npmrc_is_classified(self):
        self.put(".npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.assertIn(os.path.join(self.root, ".npmrc"), sg.readable_files([self.root], HOME, EMPTY))

    def test_tracked_protected(self):
        self.put(".env.test")
        self.put(".env.example")
        self.put(".npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.put("pkg/.npmrc", npmrc_line("_auth" + "Token", "abc123"))
        self.put(".env")
        self.track(".env.test", ".env.example", ".npmrc", "pkg/.npmrc")
        self.assertEqual(sorted(sg.tracked_protected(self.root, HOME, EMPTY)),
                         sorted([os.path.join(self.root, ".env.test"), os.path.join(self.root, "pkg", ".npmrc")]))

    def test_not_secret_removes_a_tracked_file(self):
        self.put(".env.test")
        self.track(".env.test")
        settings = sg.Settings((), {"app": (".env.*",)})
        self.assertEqual(sg.tracked_protected(self.root, HOME, settings), [])
        self.assertIn(os.path.join(self.root, ".env.test"), sg.readable_files([self.root], HOME, settings))
        self.assertNotIn(os.path.join(self.root, ".env.test"), sg.readable_files([self.root], HOME, EMPTY))

    def test_tracked_symlink_to_a_secret_is_not_readable(self):
        self.put(".env")
        for link in (".npmrc", ".env.link", "settings.txt"):
            os.symlink(".env", os.path.join(self.root, link))
        self.track(".npmrc", ".env.link", "settings.txt")
        settings = sg.Settings((), {"app": (".npmrc", ".env.link", "settings.txt")})
        self.assertEqual(sg.readable_files([self.root], HOME, EMPTY), [])
        self.assertEqual(sg.readable_files([self.root], HOME, settings), [])
        self.assertNotIn(os.path.join(self.root, ".env"), sg.tracked_protected(self.root, HOME, settings))

    def test_tracked_protected_classifies_a_symlink_by_its_own_name(self):
        self.put(".env")
        self.put(".env.test")
        self.put("notes.md")
        os.symlink(".env", os.path.join(self.root, "settings.txt"))
        os.symlink(".env.test", os.path.join(self.root, "current"))
        os.symlink("notes.md", os.path.join(self.root, ".env.link"))
        self.track("settings.txt", "current", ".env.link")
        self.assertEqual(sg.tracked_protected(self.root, HOME, EMPTY), [os.path.join(self.root, ".env.link")])
        settings = sg.Settings((), {"app": (".env.*",)})
        self.assertEqual(sg.tracked_protected(self.root, HOME, settings), [])

    def test_tracked_symlink_to_a_plain_file_is_readable_by_real_path(self):
        self.put("notes.md")
        os.symlink("notes.md", os.path.join(self.root, "link.md"))
        os.symlink("notes.md", os.path.join(self.root, ".env.link"))
        self.track("notes.md", "link.md", ".env.link")
        self.assertEqual(sg.readable_files([self.root], HOME, EMPTY), [])
        settings = sg.Settings((), {"app": (".env.link",)})
        self.assertEqual(sg.readable_files([self.root], HOME, settings), [os.path.join(self.root, "notes.md")])

    def test_failed_ls_files_raises_for_tracked_protected_only(self):
        self.put(".npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.track(".npmrc")
        self.assertEqual(sg.readable_files([self.root], HOME, EMPTY), [os.path.join(self.root, ".npmrc")])
        with open(os.path.join(self.root, ".git", "index"), "wb") as fh:
            fh.write(b"corrupt")
        with self.assertRaises(sg.GuardError) as ctx:
            sg.tracked_protected(self.root, HOME, EMPTY)
        self.assertIn(self.root, str(ctx.exception))
        self.assertIn("git ls-files failed", str(ctx.exception))
        self.assertEqual(sg.readable_files([self.root], HOME, EMPTY), [])

    def test_first_origin_url_names_the_repository(self):
        git(self.root, "remote", "set-url", "--add", "origin", "git@example.invalid:x/other.git")
        self.put(".env.test")
        self.track(".env.test")
        settings = sg.Settings((), {"app": (".env.*",)})
        self.assertEqual(sg.tracked_protected(self.root, HOME, settings), [])

    def test_empty_origin_url_resets_the_list(self):
        self.put(".env.test")
        self.track(".env.test")
        listed = [os.path.join(self.root, ".env.test")]
        stale = sg.Settings((), {"app": (".env.*",)})
        real = sg.Settings((), {"real": (".env.*",)})
        git(self.root, "config", "--add", "remote.origin.url", "")
        self.assertEqual(sg._repo_name(self.root), "")
        self.assertEqual(sg.tracked_protected(self.root, HOME, stale), listed)
        git(self.root, "config", "--add", "remote.origin.url", "git@example.invalid:x/real.git")
        self.assertEqual(sg._repo_name(self.root), "real")
        self.assertEqual(sg.tracked_protected(self.root, HOME, stale), listed)
        self.assertEqual(sg.tracked_protected(self.root, HOME, real), [])

    def test_conflicted_path_is_listed_once(self):
        self.put(".env.test", "base\n")
        self.track(".env.test")
        git(self.root, "commit", "-q", "-m", "base")
        branch = git(self.root, "rev-parse", "--abbrev-ref", "HEAD").strip()
        git(self.root, "checkout", "-q", "-b", "side")
        self.put(".env.test", "side\n")
        git(self.root, "commit", "-q", "-am", "side")
        git(self.root, "checkout", "-q", branch)
        self.put(".env.test", "main\n")
        git(self.root, "commit", "-q", "-am", "main")
        git(self.root, "merge", "side", check=False)
        self.assertNotEqual(git(self.root, "ls-files", "-u"), "")
        self.assertEqual(sg.tracked_protected(self.root, HOME, EMPTY), [os.path.join(self.root, ".env.test")])

    def test_ambient_git_variables_are_ignored(self):
        self.put("packages/a/.npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.track("packages/a/.npmrc")
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        with mock.patch.dict(os.environ, {"GIT_DIR": other.name}):
            files = sg.readable_files([self.root], HOME, EMPTY)
        self.assertEqual(files, [os.path.join(self.root, "packages", "a", ".npmrc")])


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def write(self, text):
        with open(os.path.join(self.tmp.name, "secret-guard.json"), "w") as fh:
            fh.write(text)

    def test_load_settings(self):
        self.assertEqual(sg.load_settings(None), EMPTY)
        self.assertEqual(sg.load_settings(self.tmp.name), EMPTY)
        self.write(json.dumps({"exceptions": [{"command": "pnpm test:integration", "opens": ["*/.env.integration"]}],
                               "not_secret": {"app": [".env.*"]}}))
        settings = sg.load_settings(self.tmp.name)
        self.assertEqual(settings.exceptions, ((("pnpm", "test:integration"), ("*/.env.integration",)),))
        self.assertEqual(settings.not_secret, {"app": (".env.*",)})

    def test_load_settings_rejects_bad_files(self):
        bad = ["{not json", "[]", json.dumps({"other": 1}),
               json.dumps({"exceptions": [{"command": "", "opens": ["x"]}]}),
               json.dumps({"exceptions": [{"command": "a b", "opens": "x"}]}),
               json.dumps({"exceptions": [{"command": "a b", "opens": [1]}]})]
        for text in bad:
            self.write(text)
            with self.assertRaises(sg.GuardError, msg=text) as ctx:
                sg.load_settings(self.tmp.name)
            self.assertIn("secret-guard.json", str(ctx.exception))

    def test_unknown_key_is_not_echoed(self):
        self.write(json.dumps({"MARKER_KEY": 1}))
        with self.assertRaises(sg.GuardError) as ctx:
            sg.load_settings(self.tmp.name)
        self.assertNotIn("MARKER_KEY", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
