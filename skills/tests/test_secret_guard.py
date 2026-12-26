import errno, importlib.util, json, os, pathlib, shutil, subprocess, sys, tempfile, unittest
from unittest import mock

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "run-plan" / "scripts" / "secret_guard.py"
spec = importlib.util.spec_from_file_location("secret_guard", SCRIPT)
sg = importlib.util.module_from_spec(spec); spec.loader.exec_module(sg)
HOME = "/home-dir"
EMPTY = sg.Settings((), {})
DATA = "/System/Volumes/Data"
PLACEHOLDER = "${NPM_" + "TOKEN}"
HEX = "0123456789abcdef" * 4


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

    def test_matches_agrees_with_fnmatch(self):
        import fnmatch
        tuples = (sg.PROTECTED_NAMES, sg.READABLE_NAMES, sg.READABLE_HOME_PATHS, sg.PACKAGE_DIR_NAMES,
                  ("src/*.pem", "a?c", "[ab].key", "x\nkey"), ())
        patterns = {pattern for group in tuples for pattern in group}
        names = {pattern.replace("*", fill).replace("?", "b") for pattern in patterns
                 for fill in ("", "x", "a.b", "a/b", "\n")}
        names |= {prefix + name + suffix for name in set(names) for prefix in ("", "x", "/") for suffix in ("", "x", "\n")}
        for group in tuples:
            for name in names:
                expected = any(fnmatch.fnmatchcase(name, pattern) for pattern in group)
                self.assertEqual(sg._matches(name, group), expected, (name, group))
                self.assertEqual(sg._matches(name, list(group)), expected, (name, group))

    def test_readable_home_path_wins_over_name_rules(self):
        self.assertFalse(sg.is_protected("/home-dir/.ssh/.env.pub", HOME))

    def test_home_in_another_unicode_form_names_the_same_path(self):
        composed, decomposed = "/home-dir/jos\u00e9", "/home-dir/jose\u0301"
        for home, other in ((composed, decomposed), (decomposed, composed)):
            for spelled in (other, other.upper()):
                self.assertTrue(sg.is_protected(spelled + "/.ssh/id", home), (spelled, home))
                self.assertFalse(sg.is_protected(spelled + "/.ssh/config", home), (spelled, home))
                self.assertTrue(sg._is_inside(spelled + "/vault/key", home + "/vault"), (spelled, home))
            self.assertFalse(sg.is_protected("/home-dir/jose/.ssh/id", home), home)

    def test_data_volume_prefix_names_the_same_path(self):
        for path, home in ((DATA + "/home-dir/.ssh/id", HOME), ("/home-dir/.ssh/id", DATA + HOME),
                           ("/system/volumes/DATA/home-dir/.ssh/id", DATA + HOME),
                           ("/Sy\ufb06em/Volumes/Data/home-dir/.ssh/id", HOME)):
            self.assertTrue(sg.is_protected(path, home), path)
        self.assertFalse(sg.is_protected("/home-dir/.ssh/config", DATA + HOME))
        self.assertEqual(sg.without_data_volume("/Sy\ufb06em/Volumes/Data/a"), "/a")
        self.assertEqual(sg.without_data_volume(DATA), "/")
        self.assertEqual(sg.without_data_volume(DATA + "base/a"), DATA + "base/a")

    def test_node_modules_does_not_open_env_files(self):
        self.assertTrue(sg.is_protected("/work/app/node_modules/p/.env", HOME))

    def test_tool_owned_keys_are_readable(self):
        for path in ("/home-dir/.codegraph/daemon.key", "/home-dir/.claude/sessions/123." + HEX + ".key",
                     "/work/profile/sessions/9." + HEX + ".key", "/work/new\nline/sessions/9." + HEX + ".key"):
            self.assertFalse(sg.is_protected(path, HOME), path)

    def test_other_keys_near_tool_owned_keys_stay_protected(self):
        for path in ("/work/.codegraph/daemon.key", "/home-dir/.codegraph/other.key",
                     "/home-dir/.claude/sessions/server.key", "/home-dir/.claude/sessions/123.abc.key",
                     "/home-dir/.claude/sessions/123." + HEX + "0.key", "/home-dir/.claude/sessions/x1." + HEX + ".key",
                     "/home-dir/.claude/123." + HEX + ".key", "/home-dir/.ssh/sessions/123." + HEX + ".key"):
            self.assertTrue(sg.is_protected(path, HOME), path)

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


class HomeNpmrcTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.path = os.path.join(self.home, ".npmrc")

    def put(self, rel, text):
        path = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)
        return path

    def test_placeholder_file_is_returned(self):
        self.put(".npmrc", npmrc_line("_auth" + "Token", PLACEHOLDER))
        self.assertEqual(sg.safe_home_npmrc(self.home), [self.path])

    def test_missing_or_literal_file_is_not_returned(self):
        self.assertEqual(sg.safe_home_npmrc(self.home), [])
        self.put(".npmrc", npmrc_line("_auth" + "Token", "abc123"))
        self.assertEqual(sg.safe_home_npmrc(self.home), [])

    def test_fifo_is_not_read(self):
        os.mkfifo(self.path)
        with mock.patch.object(sg, "npmrc_is_safe", side_effect=AssertionError("fifo opened")):
            self.assertEqual(sg.safe_home_npmrc(self.home), [])

    def test_link_returns_a_safe_ordinary_target_only(self):
        target = self.put("dotfiles/npmrc", "registry=https://example.invalid/\n")
        os.symlink(target, self.path)
        self.assertEqual(sg.safe_home_npmrc(self.home), [target])
        self.put("dotfiles/npmrc", npmrc_line("_auth" + "Token", "abc123"))
        self.assertEqual(sg.safe_home_npmrc(self.home), [])

    def test_link_swapped_for_a_file_during_the_check_is_not_returned(self):
        os.symlink(self.put(".aws/credentials", "registry=https://example.invalid/\n"), self.path)

        def swapped(path):
            os.unlink(self.path)
            self.put(".npmrc", "registry=https://example.invalid/\n")
            return True

        with mock.patch.object(sg, "npmrc_is_safe", side_effect=swapped):
            self.assertEqual(sg.safe_home_npmrc(self.home), [])

    def test_link_to_a_protected_file_is_not_returned(self):
        for rel in (".ssh/rc", "dotfiles/.env", ".ssh/.npmrc", ".aws/a/.npmrc", ".ssh/config/.npmrc"):
            with self.subTest(rel=rel):
                os.symlink(self.put(rel, "registry=https://example.invalid/\n"), self.path)
                self.assertEqual(sg.safe_home_npmrc(self.home), [])
                os.unlink(self.path)

    def test_link_into_a_folder_with_a_protected_name_is_returned(self):
        target = self.put(".env.d/npmrc", "registry=https://example.invalid/\n")
        os.symlink(target, self.path)
        self.assertEqual(sg.safe_home_npmrc(self.home), [target])

    def test_link_to_the_target_of_a_protected_link_is_not_returned(self):
        target = self.put("plain", "registry=https://example.invalid/\n")
        os.makedirs(os.path.join(self.home, ".ssh"))
        os.symlink(target, os.path.join(self.home, ".ssh", "rc"))
        os.symlink(target, self.path)
        self.assertEqual(sg.safe_home_npmrc(self.home), [])


class TempRootsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = os.path.realpath(tmp.name)
        self.system = sg.temp_roots({})

    def test_folder_is_a_root(self):
        folder = os.path.join(self.dir, "t")
        for given in (folder, folder + "/", folder + "//", "/" + folder):
            self.assertEqual(sg.temp_roots({"TMPDIR": given}), self.system + [folder], given)
        os.mkdir(folder)
        self.assertEqual(sg.temp_roots({"TMPDIR": folder}), self.system + [folder])

    def test_folder_below_a_system_link_is_a_root(self):
        for given in ("/tmp/tl-relay-missing", "/var/tl-relay-missing"):
            self.assertEqual(sg.temp_roots({"TMPDIR": given}), self.system + [os.path.realpath(given)])

    def test_data_volume_folder_is_a_root(self):
        for given in (DATA + "/tl-relay-missing", DATA + self.dir):
            self.assertEqual(sg.temp_roots({"TMPDIR": given}), self.system + [sg.real_path(given)], given)

    def test_link_is_not_a_root(self):
        link = os.path.join(self.dir, "t")
        for target in (os.path.join(self.dir, "home/.ssh"), self.dir, "/"):
            os.symlink(target, link)
            for given in (link, link + "/", link + "/below", link + "/../below"):
                self.assertEqual(sg.temp_roots({"TMPDIR": given}), self.system, (given, target))
            os.unlink(link)


class HomeDockerConfigTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.realpath(tmp.name)
        self.folder = os.path.join(self.home, ".docker")
        self.path = os.path.join(self.folder, "config.json")

    def found(self, text):
        os.makedirs(self.folder, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(text)
        return sg.safe_home_docker_config(self.home)

    def test_config_without_a_credential_is_returned(self):
        for text in ("{}", '{"auths": {"https://example.invalid/v1/": {}}, "credsStore": "desktop", "currentContext": "c"}',
                     '{"credHelpers": {"example.invalid": "helper"}, "HttpHeaders": {}, "auths": null}',
                     '{"proxies": {"default": {"httpProxy": "http://example.invalid:3128", "noProxy": "a.invalid"}}}'):
            self.assertEqual(self.found(text), [self.path], text)

    def test_config_with_a_credential_is_not_returned(self):
        for text in ('{"auths": {"example.invalid": {"%s": "abc123"}}}' % "auth", '{"AUTHS": {"example.invalid": {"x": 1}}, "auths": {}}',
                     '{"auths": {"a": {"%s": "abc123"}, "a": {}}}' % "identityToken", '{"auths": ["abc123"]}',
                     '{"plugins": {"p": {"Pa\u017f\u017fword": "abc123"}}}', '{"httpheaders": {"X-Example": "abc123"}}',
                     '{"proxies": {"default": {"httpProxy": "http://user:abc123@example.invalid"}}}',
                     '{"proxies": {"default": {"HTTPProxy": "user:abc123@example.invalid:3128"}}}',
                     '{"proxies": {"default": {"allProxy": "http://user:abc/123@example.invalid"}}}',
                     '{"auths": {"https://user:abc123@example.invalid": {}}}',
                     '{"plugins": {"p": {"k": ["http://user:abc123@example.invalid"]}}}',
                     '{"auths": {"user:abc123@example.invalid": {}}}',
                     '{"x": {"%s": "abc123"}}' % "auth", '{"x": {"%s": "abc123"}}' % "registryToken",
                     '{"plugins": {"p": {"k": "-----' + 'BEGIN PRIVATE KEY-----"}}}'):
            self.assertEqual(self.found(text), [], text)

    def test_config_that_cannot_be_judged_is_not_returned(self):
        self.assertEqual(sg.safe_home_docker_config(self.home), [])
        for text in ("", "[]", '{"auths": {', "\ufeff{}", '{} {"auths": {}}', '{"a":' * 100000):
            self.assertEqual(self.found(text), [], text[:20])
        os.unlink(self.path)
        os.mkfifo(self.path)
        self.assertEqual(sg.safe_home_docker_config(self.home), [])

    def test_linked_config_is_not_returned(self):
        self.found("{}")
        other = os.path.join(self.home, "other")
        os.rename(self.folder, other)
        os.symlink(other, self.folder)
        self.assertEqual(sg.safe_home_docker_config(self.home), [])
        os.unlink(self.folder)
        os.mkdir(self.folder)
        os.symlink(os.path.join(other, "config.json"), self.path)
        self.assertEqual(sg.safe_home_docker_config(self.home), [])


class RepoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.realpath(self.tmp.name)
        git(self.root, "init", "-q")
        git(self.root, "config", "core.excludesFile", "/dev/null")
        git(self.root, "remote", "add", "origin", "git@example.invalid:x/app.git")

    def put(self, rel, text="MARKER\n"):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as fh:
            fh.write(text)

    def track(self, *rels):
        git(self.root, "add", "-f", *rels)

    def commit(self, *rels):
        self.track(*rels)
        git(self.root, "commit", "-q", "-m", "x")

    def readable(self, home=HOME):
        return sorted(os.path.relpath(path, self.root) for path in sg.readable_files([self.root], home, EMPTY))

    def test_committed_env_files_are_readable(self):
        committed = [".env", ".env.test", "a \u1ec7/.env.stage", "b/.ENV.stage"]
        for rel in (*committed, ".env.local"):
            self.put(rel)
        self.commit(*committed)
        self.assertEqual(self.readable(), committed)

    def test_env_files_only_in_the_index_stay_closed(self):
        self.put("notes.md")
        self.commit("notes.md")
        self.put(".env.stage")
        self.put(".env.local")
        self.track(".env.stage")
        git(self.root, "add", "-N", ".env.local")
        self.assertEqual(self.readable(), [])

    def test_env_file_that_replaces_a_committed_directory_stays_closed(self):
        self.put(".env/readme")
        self.commit(".env/readme")
        shutil.rmtree(os.path.join(self.root, ".env"))
        self.put(".env")
        self.track(".env")
        self.assertEqual(self.readable(), [])

    def test_ignored_env_files_stay_closed_when_committed(self):
        self.put(".gitignore", ".env.*\n!.env.integration\n")
        self.put(".env.test")
        self.put(".env.integration")
        self.commit(".env.test", ".env.integration")
        self.assertEqual(self.readable(), [".env.integration"])

    def test_committed_keys_and_npmrc_credentials_stay_closed(self):
        keys = ["a.key", "a.pem", "a.p8", "a.p12", "a.jks", "a.keystore", ".env.pem", ".env.prod.key", "b/.env.PEM",
                ".env.keys", "b/.ENV.Keys"]
        for rel in keys:
            self.put(rel)
        self.put(".npmrc", npmrc_line("_auth" + "Token", "abc123"))
        self.commit(".npmrc", *keys)
        self.assertEqual(self.readable(), [])

    def test_committed_env_in_a_protected_home_directory_stays_closed(self):
        self.put(".aws/.env")
        self.put("app/.env")
        self.commit(".aws/.env", "app/.env")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        linked = os.path.join(outside.name, "home")
        os.symlink(self.root, linked)
        for home in (self.root, linked):
            self.assertEqual(self.readable(home=home), ["app/.env"], home)

    def test_failed_git_check_keeps_env_files_closed(self):
        self.put(".env.test")
        self.commit(".env.test")
        real = sg._git
        for name in ("ls-tree", "check-ignore"):
            def fail(root, *args, **kwargs):
                if args[0] == name:
                    return subprocess.CompletedProcess(args, 128, b"", b"")
                return real(root, *args, **kwargs)

            with mock.patch.object(sg, "_git", side_effect=fail):
                self.assertEqual(self.readable(), [], name)

    def test_unreadable_ignore_file_keeps_env_files_closed(self):
        self.put("rules", ".env.*\n")
        os.symlink("rules", os.path.join(self.root, ".gitignore"))
        self.put(".env.test")
        self.commit(".env.test")
        self.assertEqual(self.readable(), [])

    def test_git_checks_run_only_for_env_names(self):
        self.put("notes.md")
        self.put("a.pem")
        self.commit("notes.md", "a.pem")
        with mock.patch.object(sg, "_git", wraps=sg._git) as run:
            self.assertEqual(self.readable(), [])
        self.assertEqual({call.args[1] for call in run.call_args_list} & {"ls-tree", "check-ignore"}, set())

    def test_committed_env_link_to_a_home_secret_stays_closed_behind_a_linked_home(self):
        self.put(".aws/credentials")
        os.symlink(".aws/credentials", os.path.join(self.root, ".env"))
        self.commit(".env")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        linked = os.path.join(outside.name, "home")
        os.symlink(self.root, linked)
        for home in (self.root, linked):
            self.assertEqual(self.readable(home=home), [], home)

    def test_ls_tree_runs_without_path_arguments(self):
        self.put(".env.test")
        self.commit(".env.test")
        with mock.patch.object(sg, "_git", wraps=sg._git) as run:
            self.assertEqual(self.readable(), [".env.test"])
        trees = [call.args[1:] for call in run.call_args_list if call.args[1] == "ls-tree"]
        self.assertEqual(trees, [("ls-tree", "-r", "-z", "--name-only", "HEAD")])

    def test_git_root(self):
        self.put("a/b/f.txt")
        self.assertEqual(sg.git_root(os.path.join(self.root, "a", "b")), self.root)
        self.assertEqual(sg.git_root(os.path.join(self.root, "a", "b", "f.txt")), self.root)
        self.assertIsNone(sg.git_root("/nonexistent-dir"))

    def test_git_root_matches_rev_parse(self):
        self.put("a/b/f.txt")
        self.track("a/b/f.txt")
        git(self.root, "commit", "-q", "-m", "one")
        worktree = os.path.join(self.root, "wt")
        git(self.root, "worktree", "add", "-q", worktree, "-b", "other")
        sub_source = tempfile.TemporaryDirectory()
        self.addCleanup(sub_source.cleanup)
        git(sub_source.name, "init", "-q")
        git(sub_source.name, "commit", "-q", "--allow-empty", "-m", "s")
        git(self.root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", sub_source.name, "sub")
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        link = os.path.join(outside.name, "link")
        os.symlink(os.path.join(self.root, "a"), link)

        def rev_parse(path):
            directory = path if os.path.isdir(path) else os.path.dirname(path)
            if not os.path.isdir(directory):
                return None
            env = {key: value for key, value in os.environ.items() if key not in sg.REPO_GIT_VARS}
            result = subprocess.run(["git", "-C", directory, "rev-parse", "--show-toplevel"], capture_output=True,
                                    env=env)
            top = result.stdout.decode().strip()
            return os.path.realpath(top) if result.returncode == 0 and top else None

        empty_git = os.path.join(self.root, "empty-git")
        os.makedirs(os.path.join(empty_git, ".git"))
        dangling = os.path.join(self.root, "dangling")
        os.makedirs(dangling)
        os.symlink("/nonexistent-dir", os.path.join(dangling, ".git"))
        bare = os.path.join(self.root, "vendor", "bare.git")
        os.makedirs(os.path.dirname(bare))
        git(self.root, "init", "-q", "--bare", bare)
        nowhere = os.path.join(self.root, "nowhere")
        os.makedirs(nowhere)
        with open(os.path.join(nowhere, ".git"), "w") as fh:
            fh.write("gitdir: /nonexistent-dir\n")
        moved = os.path.join(self.root, "moved")
        os.makedirs(os.path.join(moved, "deep"))
        git(moved, "init", "-q")
        git(moved, "config", "core.worktree", os.path.join(self.root, "a"))
        layouts = []

        def layout(name, *init):
            directory = os.path.join(self.root, "layouts", name)
            os.makedirs(os.path.join(directory, "deep"))
            git(directory, "init", "-q", *init)
            layouts.append(directory)
            return directory, os.path.join(directory, ".git")

        def write(text, *parts):
            with open(os.path.join(*parts), "w") as fh:
                fh.write(text)

        for name in ("objects", "refs"):
            shutil.rmtree(os.path.join(layout("no-" + name)[1], name))
        write("junk\n", layout("junk-head")[1], "HEAD")
        write("0" * 40 + "\n", layout("detached-head")[1], "HEAD")
        version = "[core]\nrepositoryformatversion = 0\n"
        for number, config in enumerate((version + "bare = true\n", version + "bare\n", version + "[core] bare = yes\n",
                                         version + "[CORE]\n\tBare = 1\n", "[core]\nrepositoryformatversion = 99\n",
                                         "[core]\nrepositoryformatversion = 1\n[extensions]\nexample = 1\n",
                                         "[core]\nworktree = ../../objects-elsewhere\n", "junk\n[core]\n",
                                         "[core\n", "", version + "bare = false\n; bare = true\n")):
            write(config, layout("config-" + str(number))[1], "config")
        os.makedirs(os.path.join(self.root, "layouts", "objects-elsewhere"))
        directory, git_dir = layout("worktree-config")
        git(directory, "config", "extensions.worktreeConfig", "true")
        write("[core]\nworktree = " + self.root + "/a\n", git_dir, "config.worktree")
        git_dir = layout("common-elsewhere")[1]
        shutil.rmtree(os.path.join(git_dir, "objects"))
        write(os.path.join(self.root, ".git") + "\n", git_dir, "commondir")
        plain_folder = os.path.join(self.root, "layouts", "file-to-plain-folder")
        os.makedirs(os.path.join(plain_folder, "deep"))
        write("gitdir: " + os.path.join(self.root, "a") + "\n", plain_folder, ".git")
        layouts.append(plain_folder)
        separate = os.path.join(outside.name, "separate")
        layout("separate", "--separate-git-dir", separate)
        elsewhere = os.path.join(outside.name, "elsewhere")
        directory = layout("separate-with-worktree", "--separate-git-dir", elsewhere)[0]
        git(directory, "config", "core.worktree", os.path.join(self.root, "a"))
        seeded = os.path.join(outside.name, "seeded.git")
        git(self.root, "clone", "-q", "--bare", self.root, seeded)
        bare_worktree = os.path.join(self.root, "layouts", "worktree-of-bare")
        git(seeded, "worktree", "add", "-q", bare_worktree, "-b", "third")
        layouts.append(bare_worktree)
        paths = [os.path.join(directory, *parts) for directory in layouts for parts in ((), ("deep",), (".git",))]
        paths += [os.path.join(empty_git, ".git"), separate, os.path.join(separate, "refs"),
                  os.path.join(self.root, ".git", "worktrees", "wt")]
        paths += [empty_git, os.path.join(empty_git, "x"), dangling, bare, os.path.join(bare, "refs"), nowhere,
                 moved, os.path.join(moved, "deep"), self.root, os.path.join(self.root, "a", "b"), os.path.join(self.root, "a", "b", "f.txt"),
                 os.path.join(self.root, "a", "b", "missing.txt"), os.path.join(self.root, "missing", "x"),
                 worktree, os.path.join(worktree, "a"), os.path.join(self.root, "sub"),
                 os.path.join(self.root, ".git"), os.path.join(self.root, ".git", "refs"), link,
                 outside.name, "/nonexistent-dir", "/"]
        for path in paths:
            with self.subTest(path=os.path.relpath(path, self.root)):
                self.assertEqual(sg.git_root(path), rev_parse(path))

    def test_git_root_of_a_plain_repository_or_worktree_starts_no_git(self):
        self.put("a/f.txt")
        self.track("a/f.txt")
        git(self.root, "commit", "-q", "-m", "one")
        worktree = os.path.join(self.root, "wt")
        git(self.root, "worktree", "add", "-q", worktree, "-b", "other")
        with mock.patch.object(sg, "_git", side_effect=AssertionError("git run")):
            for root in (self.root, worktree):
                self.assertEqual(sg.git_root(os.path.join(root, "a")), root)

    def test_broken_git_entry_gives_no_file_and_raises_for_tracked(self):
        os.makedirs(os.path.join(self.root, "broken"))
        with open(os.path.join(self.root, "broken", ".git"), "w") as fh:
            fh.write("gitdir: /nonexistent-dir\n")
        broken = os.path.join(self.root, "broken")
        self.assertEqual(sg.readable_files([broken], HOME, EMPTY), [])
        with self.assertRaises(sg.GuardError):
            sg.tracked_protected(broken, HOME, EMPTY)

    def test_repo_name_is_not_read_without_settings_entries(self):
        self.put(".env.test")
        self.track(".env.test")
        with mock.patch.object(sg, "_repo_name", side_effect=AssertionError("git config run")):
            self.assertEqual(sg.tracked_protected(self.root, HOME, EMPTY),
                             [os.path.join(self.root, ".env.test")])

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
        with mock.patch.object(sg, "protected_link_targets", return_value=[]), \
                mock.patch.object(sg.os.path, "realpath", wraps=os.path.realpath) as realpath:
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

    def test_committed_env_link_into_a_folder_with_a_protected_name_is_readable(self):
        self.put(".env.d/dev")
        os.symlink(".env.d/dev", os.path.join(self.root, ".env"))
        self.track(".env", ".env.d/dev")
        git(self.root, "commit", "-q", "-m", "env")
        self.assertIn(os.path.join(self.root, ".env.d", "dev"), sg.readable_files([self.root], HOME, EMPTY))

    def test_tracked_link_into_a_protected_home_folder_is_not_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = os.path.realpath(tmp)
            os.makedirs(os.path.join(home, ".ssh"))
            target = os.path.join(home, ".ssh", ".npmrc")
            with open(target, "w") as fh:
                fh.write("registry=https://example.invalid/\n")
            os.symlink(target, os.path.join(self.root, ".npmrc"))
            self.track(".npmrc")
            self.assertEqual(sg.readable_files([self.root], home, EMPTY), [])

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

    def test_tracked_link_to_a_protected_link_target_is_not_readable(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        home = os.path.join(os.path.realpath(outside.name), "home")
        vault = os.path.join(os.path.realpath(outside.name), "vault")
        os.makedirs(os.path.join(home, ".ssh"))
        os.makedirs(vault)
        for name in ("work", "free"):
            pathlib.Path(vault, name).write_text("MARKER\n")
        os.symlink(os.path.join(vault, "work"), os.path.join(home, ".ssh", "work"))
        for link, name in ((".npmrc", "work"), (".env.link", "work"), ("a/.npmrc", "free"), (".env.free", "free")):
            os.makedirs(os.path.dirname(os.path.join(self.root, link)), exist_ok=True)
            os.symlink(os.path.join(vault, name), os.path.join(self.root, link))
        self.track(".npmrc", ".env.link", "a/.npmrc", ".env.free")
        settings = sg.Settings((), {"app": (".env.*",)})
        free = [os.path.join(vault, "free")]
        self.assertEqual(sg.readable_files([self.root], HOME, settings), free + [os.path.join(vault, "work")])
        with mock.patch.object(sg, "protected_link_targets", wraps=sg.protected_link_targets) as targets:
            self.assertEqual(sg.readable_files([self.root], home, settings), free)
        self.assertEqual(targets.call_count, 1)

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

    def test_blocking_files_leave_out_committed_env_files(self):
        self.put(".gitignore", ".env.local\n")
        self.put(".npmrc", npmrc_line("_auth" + "Token", "abc123"))
        for rel in (".env.test", ".env.keys", ".env.local", "a.keystore"):
            self.put(rel)
        self.commit(".env.test", ".env.keys", ".env.local", "a.keystore", ".npmrc")
        blocking = [os.path.join(self.root, rel) for rel in (".env.keys", ".env.local", ".npmrc", "a.keystore")]
        self.assertEqual(sorted(sg.blocking_files(self.root, HOME, EMPTY)), blocking)
        self.assertIn(os.path.join(self.root, ".env.test"), sg.tracked_protected(self.root, HOME, EMPTY))

    def test_blocking_files_hold_env_files_when_the_ignore_check_fails(self):
        self.put(".env.test")
        self.commit(".env.test")
        listed = [os.path.join(self.root, ".env.test")]
        with mock.patch.object(sg, "committed_env", return_value=set()):
            self.assertEqual(sg.blocking_files(self.root, HOME, EMPTY), listed)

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


class ProfileTextTest(unittest.TestCase):
    def test_log_profile_text(self):
        profile = sg.build_profile("/home-dir", log_tag="t1")
        self.assertIn("(with report)", profile)
        self.assertIn('(with message "t1")', profile)
        self.assertNotIn("(deny", profile)

    def test_empty_home_is_refused(self):
        with self.assertRaises(sg.GuardError):
            sg.build_profile("")

    def test_unwritable_canary_location_raises_guard_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = os.path.join(tmp, "file")
            pathlib.Path(blocker).write_text("x")
            with self.assertRaises(sg.GuardError):
                sg.ensure_canary(blocker)

    def test_canary_is_written_once_and_not_reopened(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = sg.ensure_canary(tmp)
            self.assertEqual(pathlib.Path(path).read_text(), "TL_RELAY_CANARY\n")
            os.chmod(path, 0)
            self.assertEqual(sg.ensure_canary(tmp), path)
            os.chmod(path, 0o600)


@unittest.skipUnless(sys.platform == "darwin", "needs sandbox-exec")
class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.realpath(self.tmp.name)
        self.home = os.path.join(self.dir, "home")
        self.put(".env", "MARKER_ENV")
        self.put("sub/.env.stage", "MARKER_STAGE")
        self.put("server.key", "MARKER_KEY")
        self.put(".npmrc", "MARKER_NPMRC")
        self.put(".env.example", "MARKER_EXAMPLE")
        self.put("control.txt", "MARKER_CONTROL")
        self.put("home/.ssh/id", "MARKER_SSH")
        self.put("home/.ssh/config", "MARKER_CONFIG_SSH")

    def put(self, relative, text):
        path = os.path.join(self.dir, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        pathlib.Path(path).write_text(text)
        return path

    def path(self, relative):
        return os.path.join(self.dir, relative)

    def run_in(self, *cmd, **profile_args):
        profile_args.setdefault("temp", ())
        return subprocess.run(sg.wrap(cmd, sg.build_profile(self.home, **profile_args)), capture_output=True,
                              text=True, cwd=self.dir)

    def assertNoMarker(self, result, *markers):
        for marker in markers:
            self.assertNotIn(marker, result.stdout + result.stderr)

    def test_denied_reads_show_no_marker(self):
        os.symlink(self.path(".env"), self.path("plain-link.txt"))
        protected = ("MARKER_ENV", "MARKER_STAGE", "MARKER_KEY", "MARKER_NPMRC", "MARKER_SSH")
        for cmd in (("/bin/cat", self.path(".env")), ("/usr/bin/head", "-1", self.path(".env")),
                    ("/usr/bin/python3", "-c", "print(open(%r).read())" % self.path("server.key")),
                    ("/bin/cat", self.path("plain-link.txt")),
                    ("/bin/cp", "-c", self.path(".env"), self.path("x.txt"))):
            result = self.run_in(*cmd)
            self.assertNoMarker(result, *protected)
        self.assertFalse(os.path.exists(self.path("x.txt")) and "MARKER_ENV" in pathlib.Path(self.path("x.txt")).read_text())
        grep = self.run_in("/usr/bin/grep", "-rn", "MARKER_", self.dir)
        self.assertNoMarker(grep, *protected)
        self.assertIn("MARKER_CONTROL", grep.stdout)
        self.assertIn("MARKER_EXAMPLE", grep.stdout)

    def test_rename_then_read_is_denied(self):
        self.assertNotEqual(self.run_in("/bin/mv", self.path("server.key"), self.path("moved.txt")).returncode, 0)
        self.assertTrue(os.path.exists(self.path("server.key")))

    def test_rename_of_the_parent_directory_keeps_the_denial(self):
        self.run_in("/bin/mv", self.path("sub"), self.path("moved"))
        result = self.run_in("/bin/cat", self.path("moved/.env.stage"))
        self.assertNotEqual(result.returncode, 0)
        self.assertNoMarker(result, "MARKER_STAGE")

    def test_new_hard_link_is_denied(self):
        self.assertNotEqual(self.run_in("/bin/ln", self.path(".env"), self.path("link.txt")).returncode, 0)

    def test_other_letter_case_is_denied(self):
        for relative in (".ENV", "Server.KEY", "sub/.ENV.STAGE", "home/.SSH/ID"):
            result = self.run_in("/bin/cat", self.path(relative))
            self.assertNoMarker(result, "MARKER_ENV", "MARKER_KEY", "MARKER_STAGE", "MARKER_SSH")

    def test_readable_file_can_be_read_and_replaced(self):
        npmrc = self.path(".npmrc")
        self.assertIn("MARKER_NPMRC", self.run_in("/bin/cat", npmrc, readable=[npmrc]).stdout)
        self.assertEqual(self.run_in("/bin/rm", npmrc, readable=[npmrc]).returncode, 0)
        self.assertFalse(os.path.exists(npmrc))

    def test_opened_glob(self):
        opened = ["*/sub/.env.stage"]
        self.assertIn("MARKER_STAGE", self.run_in("/bin/cat", self.path("sub/.env.stage"), opened=opened).stdout)
        self.assertNoMarker(self.run_in("/bin/cat", self.path(".env"), opened=opened), "MARKER_ENV")

    def test_opened_glob_with_quote_and_brackets(self):
        odd = self.put('a"b (c)+[d]/.env.odd', "MARKER_ODD")
        opened = [os.path.join(self.dir, 'a"b (c)+[d]', "*")]
        self.assertIn("MARKER_ODD", self.run_in("/bin/cat", odd, opened=opened).stdout)
        self.assertNoMarker(self.run_in("/bin/cat", self.path(".env"), opened=opened), "MARKER_ENV")

    def test_delete_grants_no_read(self):
        self.assertNoMarker(self.run_in("/bin/cat", self.path(".env"), delete=True), "MARKER_ENV")
        self.assertEqual(self.run_in("/bin/rm", self.path(".env"), delete=True).returncode, 0)
        self.assertFalse(os.path.exists(self.path(".env")))

    def test_temp_root_is_exempt(self):
        result = self.run_in("/bin/cat", self.path(".env"), temp=[self.dir])
        self.assertIn("MARKER_ENV", result.stdout)

    def test_home_paths(self):
        self.assertNoMarker(self.run_in("/bin/cat", self.path("home/.ssh/id")), "MARKER_SSH")
        self.assertIn("MARKER_CONFIG_SSH", self.run_in("/bin/cat", self.path("home/.ssh/config")).stdout)

    def test_profile_opens_tool_owned_keys_only(self):
        for relative in ("home/.codegraph/daemon.key", "profile/sessions/123." + HEX + ".key",
                         "new\nline/sessions/123." + HEX + ".key"):
            self.assertIn("MARKER_TOOL", self.run_in("/bin/cat", self.put(relative, "MARKER_TOOL")).stdout, relative)
        for relative in ("other/.codegraph/daemon.key", "profile/sessions/server.key", "profile/sessions/123.abc.key",
                         "profile/sessions/123." + HEX + "0.key", "home/.ssh/sessions/123." + HEX + ".key"):
            self.assertNoMarker(self.run_in("/bin/cat", self.put(relative, "MARKER_REAL")), "MARKER_REAL")

    def test_settings_file_cannot_be_written(self):
        for kind in ("file", "link", "missing"):
            settings = self.path(kind + "/secret-guard.json")
            kept = self.put(kind + "-kept.json" if kind == "link" else kind + "/secret-guard.json", "MARKER_SETTINGS")
            if kind == "link":
                self.link(kept, kind + "/secret-guard.json")
            elif kind == "missing":
                os.remove(kept)
            source = self.put(kind + "/new", "MARKER_NEW")
            args = {"settings_path": settings, "temp": [self.dir], "delete": True, "opened": [self.dir + "/*"]}
            attempts = [("/bin/sh", "-c", "echo x >> " + settings), ("/bin/sh", "-c", "echo x > " + settings.upper()),
                        ("/bin/mv", "-f", source, settings), ("/bin/cp", source, settings), ("/bin/ln", source, settings),
                        ("/bin/ln", "-sf", source, settings)]
            if kind != "missing":
                attempts += [("/bin/rm", "-f", settings), ("/bin/mv", settings, self.path("away")),
                             ("/bin/sh", "-c", "echo x >> " + kept),
                             ("/bin/sh", "-c", "/bin/ln " + kept + " " + self.path("hard") + " && echo x >> " + self.path("hard"))]
            for attempt in attempts:
                self.assertNotEqual(self.run_in(*attempt, **args).returncode, 0, (kind, attempt))
            if kind == "missing":
                self.assertFalse(os.path.lexists(settings))
            else:
                self.assertEqual(self.run_in("/bin/cat", settings, **args).stdout, "MARKER_SETTINGS")
            self.assertEqual(self.run_in("/bin/sh", "-c", "echo x > " + self.path(kind + "/other"), **args).returncode, 0)

    def test_log_profile_allows_and_reports_a_settings_write(self):
        settings = self.path("tl/secret-guard.json")
        self.put("tl/secret-guard.json", "old")
        profile = sg.build_profile(self.home, log_tag="t1", settings_path=settings)
        self.assertNotIn("(deny", profile)
        self.assertIn('(allow file-write* file-write-unlink file-link (with report) (with message "t1") (literal "', profile)
        result = self.run_in("/bin/sh", "-c", "echo new > " + settings, log_tag="t1", settings_path=settings)
        self.assertEqual((result.returncode, pathlib.Path(settings).read_text()), (0, "new\n"))

    def test_log_profile_allows_the_read(self):
        self.assertIn("MARKER_ENV", self.run_in("/bin/cat", self.path(".env"), log_tag="t1").stdout)

    def test_protected_names_under_node_modules_can_be_replaced(self):
        self.put("node_modules/p/.env", "MARKER_PKG")
        self.put("node_modules/q/keep.txt", "keep")
        self.assertNoMarker(self.run_in("/bin/cat", self.path("node_modules/p/.env")), "MARKER_PKG")
        self.assertEqual(self.run_in("/bin/rm", "-rf", self.path("node_modules/p")).returncode, 0)
        link = self.run_in("/bin/ln", self.path("control.txt"), self.path("node_modules/q/.env"))
        self.assertEqual(link.returncode, 0, link.stderr)

    def test_package_keys_and_certificates_can_be_read(self):
        self.put("node_modules/p/test.key", "MARKER_PKG_KEY")
        self.assertIn("MARKER_PKG_KEY", self.run_in("/bin/cat", self.path("node_modules/p/test.key")).stdout)

    def test_programs_that_leave_the_sandbox(self):
        self.assertEqual(self.run_in("/bin/ps", "-p", "1", "-o", "pid=").returncode, 0)
        inner = sg.build_profile(self.home, temp=(), delete=True)
        nested = sg.wrap(["/bin/echo", "inner"], inner)
        self.assertIn("inner", self.run_in(*nested).stdout)
        deny = sg.wrap(["/bin/cat", self.path(".env")], inner)
        self.assertNoMarker(self.run_in(*deny), "MARKER_ENV")

    def test_command_after_ps_stays_guarded(self):
        result = self.run_in("/bin/sh", "-c", "/bin/ps -p 1 -o pid=; /bin/cat " + self.path(".env"))
        self.assertNoMarker(result, "MARKER_ENV")

    def test_paths_with_quotes_and_regex_characters(self):
        odd = self.put('a"b (c)+[d]/ok.txt', "MARKER_ODD")
        self.put('a"b (c)+[d]/.env', "MARKER_ODD_ENV")
        self.assertIn("MARKER_ODD", self.run_in("/bin/cat", odd, readable=[odd]).stdout)
        sibling = self.run_in("/bin/cat", os.path.join(os.path.dirname(odd), ".env"), readable=[odd])
        self.assertNoMarker(sibling, "MARKER_ODD_ENV")

    def test_home_with_regex_characters(self):
        self.home = os.path.join(self.dir, 'h (x)+"')
        self.put('h (x)+"/.ssh/id', "MARKER_ODD_SSH")
        self.assertNoMarker(self.run_in("/bin/cat", os.path.join(self.home, ".ssh", "id")), "MARKER_ODD_SSH")

    def make_linked_home(self):
        dotfiles = os.path.join(self.dir, "dotfiles")
        self.put("dotfiles/ssh/id", "MARKER_LINKED_SSH")
        self.put("dotfiles/ssh/config", "MARKER_LINKED_CONFIG")
        self.put("dotfiles/ssh/x.pub", "MARKER_LINKED_PUB")
        self.put("dotfiles/netrc", "MARKER_LINKED_NETRC")
        os.symlink(os.path.join(dotfiles, "ssh"), os.path.join(self.home, ".ssh.new"))
        os.rename(os.path.join(self.home, ".ssh"), os.path.join(self.dir, "old-ssh"))
        os.rename(os.path.join(self.home, ".ssh.new"), os.path.join(self.home, ".ssh"))
        os.symlink(os.path.join(dotfiles, "netrc"), os.path.join(self.home, ".netrc"))
        return os.path.join(self.home, ".ssh")

    def test_symlinked_home_paths_are_denied_by_target(self):
        ssh = self.make_linked_home()
        for relative in (".ssh/id", ".netrc"):
            self.assertNoMarker(self.run_in("/bin/cat", os.path.join(self.home, relative)),
                                "MARKER_LINKED_SSH", "MARKER_LINKED_NETRC")
        self.assertIn("MARKER_LINKED_CONFIG", self.run_in("/bin/cat", os.path.join(ssh, "config")).stdout)
        self.assertIn("MARKER_LINKED_PUB", self.run_in("/bin/cat", os.path.join(ssh, "x.pub")).stdout)

    def test_opened_home_glob_opens_the_symlink_target(self):
        ssh = self.make_linked_home()
        result = self.run_in("/bin/cat", os.path.join(ssh, "id"), opened=[os.path.join(ssh, "*")])
        self.assertIn("MARKER_LINKED_SSH", result.stdout)

    def link(self, target, relative):
        path = self.path(relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(target, path)
        return path

    def test_opened_exact_path_that_is_a_symlink_opens(self):
        target = self.put("home/dotfiles/gh-hosts.yml", "MARKER_GH")
        link = self.link(target, "home/.config/gh/hosts.yml")
        self.assertNoMarker(self.run_in("/bin/cat", link), "MARKER_GH")
        self.assertIn("MARKER_GH", self.run_in("/bin/cat", link, opened=[link]).stdout)
        self.assertIn("MARKER_GH", self.run_in("/bin/cat", link, opened=[self.path("home/.config/gh/*")]).stdout)

    def test_home_spelled_with_the_data_volume_prefix_is_protected(self):
        self.home = DATA + self.home
        self.assertTrue(os.path.isdir(self.home))
        target = self.put("home/dotfiles/id_work", "MARKER_WORK")
        self.link(target, "home/.ssh/id_work")
        for path in (self.path("home/.ssh/id"), DATA + self.path("home/.ssh/id"), target):
            self.assertNoMarker(self.run_in("/bin/cat", path), "MARKER_SSH", "MARKER_WORK")
        self.assertIn("MARKER_CONFIG_SSH", self.run_in("/bin/cat", self.path("home/.ssh/config")).stdout)
        for opened in ([self.home + "/.ssh/*"], [self.home + "/.ssh/id"]):
            self.assertIn("MARKER_SSH", self.run_in("/bin/cat", self.path("home/.ssh/id"), opened=opened).stdout)

    def test_home_link_stored_with_the_data_volume_prefix_is_denied_by_target(self):
        key = self.put("vault/work", "MARKER_WORK")
        deep = self.put("vault/keys/deep", "MARKER_DEEP")
        self.link(DATA + key, "home/.ssh/work")
        self.link(DATA + os.path.dirname(deep), "home/.ssh/keys")
        for path in (key, deep, self.path("home/.ssh/work"), self.path("home/.ssh/keys/deep")):
            self.assertNoMarker(self.run_in("/bin/cat", path), "MARKER_WORK", "MARKER_DEEP")
        opened = [self.path("home/.ssh/*")]
        self.assertIn("MARKER_WORK", self.run_in("/bin/cat", key, opened=opened).stdout)
        self.assertIn("MARKER_DEEP", self.run_in("/bin/cat", deep, opened=opened).stdout)

    def test_prefixed_link_to_the_home_or_above_is_harmless(self):
        plain = self.put("home/plain", "MARKER_PLAIN")
        for number, target in enumerate((self.home, self.dir, "/")):
            self.link(DATA + target, "home/.ssh/up%d" % number)
        self.assertEqual(sg.protected_link_targets(self.home), [])
        self.assertIn("MARKER_PLAIN", self.run_in("/bin/cat", plain).stdout)

    def test_prefix_stays_where_the_plain_path_is_another_place(self):
        self.assertEqual(sg.real_path("/home"), os.path.realpath("/home"))
        target = DATA + "/no-such-mirrored-directory/key"
        self.link(target, "home/.ssh/far")
        self.assertEqual(sg.protected_link_targets(self.home), [target])

    def test_home_link_to_a_device_leaves_the_device_usable(self):
        self.link("/dev/null", "home/.netrc")
        self.link("/dev/null", "home/.aws/credentials")
        self.assertEqual(self.run_in("/bin/cat", "/dev/null").returncode, 0)

    def test_home_link_to_a_parent_of_home_leaves_other_files_readable(self):
        self.link(self.dir, "home/.ssh/up")
        self.link(self.dir, "home/.aws")
        self.assertIn("MARKER_CONTROL", self.run_in("/bin/cat", self.path("control.txt")).stdout)

    def test_files_linked_from_a_protected_home_directory_are_denied(self):
        target = self.put("home/dotfiles/aws/credentials", "MARKER_AWS")
        link = self.link("../dotfiles/aws/credentials", "home/.aws/credentials")
        key = self.put("home/dotfiles/keys/work", "MARKER_WORK")
        self.put("home/dotfiles/keys/work.pub", "MARKER_PUB")
        self.link(os.path.dirname(key), "home/.ssh/keys")
        for path in (link, target, key, self.path("home/.ssh/keys/work")):
            result = self.run_in("/bin/cat", path)
            self.assertNotEqual(result.returncode, 0)
            self.assertNoMarker(result, "MARKER_AWS", "MARKER_WORK")
        self.assertIn("MARKER_PUB", self.run_in("/bin/cat", self.path("home/.ssh/keys/work.pub")).stdout)

    def test_readable_file_linked_from_ssh_stays_readable(self):
        os.remove(self.path("home/.ssh/config"))
        link = self.link(self.put("home/dotfiles/ssh-config", "MARKER_LINKED_CONFIG"), "home/.ssh/config")
        self.assertIn("MARKER_LINKED_CONFIG", self.run_in("/bin/cat", link).stdout)

    def test_opened_glob_opens_files_linked_from_the_directory(self):
        link = self.link(self.put("home/dotfiles/id_work", "MARKER_WORK"), "home/.ssh/id_work")
        other = self.link(self.put("home/dotfiles/other", "MARKER_OTHER"), "home/.ssh/other")
        self.put("home/dotfiles/keys/deep", "MARKER_DEEP")
        self.link(self.path("home/dotfiles/keys"), "home/.ssh/keys")
        deep = self.path("home/.ssh/keys/deep")
        for glob in (self.path("home/.ssh/*"), "*/.ssh/*"):
            self.assertIn("MARKER_WORK", self.run_in("/bin/cat", link, opened=[glob]).stdout)
            self.assertIn("MARKER_DEEP", self.run_in("/bin/cat", deep, opened=[glob]).stdout)
        narrow = [self.path("home/.ssh/id_*")]
        self.assertIn("MARKER_WORK", self.run_in("/bin/cat", link, opened=narrow).stdout)
        self.assertNoMarker(self.run_in("/bin/cat", other, opened=narrow), "MARKER_OTHER")
        self.assertNoMarker(self.run_in("/bin/cat", deep, opened=narrow), "MARKER_DEEP")

    def test_file_linked_from_a_linked_home_directory(self):
        ssh = self.make_linked_home()
        target = self.put("dotfiles/vault/id_work", "MARKER_WORK")
        os.symlink(target, os.path.join(ssh, "id_work"))
        self.assertNoMarker(self.run_in("/bin/cat", target), "MARKER_WORK")
        for glob in (os.path.join(ssh, "*"), "*/.ssh/*"):
            for name, marker in (("id", "MARKER_LINKED_SSH"), ("id_work", "MARKER_WORK")):
                self.assertIn(marker, self.run_in("/bin/cat", os.path.join(ssh, name), opened=[glob]).stdout)

    def test_unlistable_home_directory_raises_nothing(self):
        os.chmod(self.path("home/.ssh"), 0)
        self.addCleanup(os.chmod, self.path("home/.ssh"), 0o700)
        self.assertIn("MARKER_CONTROL", self.run_in("/bin/cat", self.path("control.txt")).stdout)

    def nested_profile(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import secret_guard as sg; "
                "print(sg.build_profile(sys.argv[2]))")
        result = self.run_in(sys.executable, "-B", "-c", code, str(SCRIPT.parent), self.home)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_profile_built_by_a_guarded_process_denies_link_targets(self):
        self.link(self.put("ordinary", "MARKER_AWS"), "home/.aws/linked")
        ssh = self.make_linked_home()
        os.symlink(self.put("vault/work", "MARKER_WORK"), os.path.join(ssh, "work"))
        nested = self.nested_profile()
        for path in (self.path("home/.aws/linked"), self.path("ordinary"), os.path.join(ssh, "work"),
                     self.path("vault/work"), os.path.join(ssh, "id")):
            result = subprocess.run(sg.wrap(["/bin/cat", path], nested), capture_output=True, text=True)
            self.assertIn("Operation not permitted", result.stderr)
            self.assertNoMarker(result, "MARKER_AWS", "MARKER_WORK", "MARKER_LINKED_SSH")
        self.assertEqual(nested, sg.build_profile(self.home))

    def test_protected_home_directory_lists_names_only(self):
        self.put("home/.aws/sub/credentials", "MARKER_AWS")
        ssh = self.make_linked_home()
        for directory, name in ((ssh + "/", "id"), (self.path("dotfiles/ssh"), "id"),
                                (self.path("home/.aws"), "sub"), (self.path("home/.aws/sub"), "credentials")):
            self.assertIn(name, self.run_in("/bin/ls", directory).stdout.split())
        for path in (os.path.join(ssh, "id"), self.path("home/.aws/sub/credentials")):
            self.assertNoMarker(self.run_in("/bin/cat", path), "MARKER_LINKED_SSH", "MARKER_AWS")
            self.assertNotEqual(self.run_in("/bin/ln", path, self.path("hard")).returncode, 0)
            self.assertNotEqual(self.run_in("/bin/rm", "-f", path).returncode, 0)
            self.assertTrue(os.path.exists(path))
        for directory in ("home/.aws", "home/.aws/sub", "dotfiles/ssh", "home/.ssh"):
            self.assertNotEqual(self.run_in("/bin/mv", self.path(directory), self.path("moved")).returncode, 0)

    def test_home_link_target_created_after_the_build_is_denied(self):
        self.link(self.path("late"), "home/.aws/missing")
        self.link(self.path("late-netrc"), "home/.netrc")
        self.link(self.path("late-keys"), "home/.ssh/keys")
        profile = sg.build_profile(self.home)
        for target in ("late", "late-netrc", "late-keys/work"):
            path = self.put(target, "MARKER_LATE")
            result = subprocess.run(sg.wrap(["/bin/cat", path], profile), capture_output=True, text=True)
            self.assertIn("Operation not permitted", result.stderr, target)
            self.assertNoMarker(result, "MARKER_LATE")

    def test_readable_and_opened_files_in_a_late_home_directory(self):
        os.rename(self.path("home/.ssh"), self.path("old-ssh"))
        ssh = self.link(self.path("late-ssh"), "home/.ssh")
        plain = sg.build_profile(self.home)
        opened = sg.build_profile(self.home, opened=[os.path.join(ssh, "id_*")])
        self.put("late-ssh/config", "MARKER_LATE_CONFIG")
        self.put("late-ssh/id_work", "MARKER_LATE_WORK")
        for profile, name, shown in ((plain, "config", True), (plain, "id_work", False), (opened, "id_work", True)):
            result = subprocess.run(sg.wrap(["/bin/cat", os.path.join(ssh, name)], profile), capture_output=True,
                                    text=True)
            self.assertEqual("MARKER_LATE" in result.stdout, shown, name)

    def test_log_profile_with_home_links_allows_everything(self):
        target = self.put("ordinary", "MARKER_AWS")
        link = self.link(target, "home/.aws/linked")
        self.link(self.path("late"), "home/.aws/missing")
        self.assertNotIn("(deny", sg.build_profile(self.home, log_tag="t1"))
        self.assertIn("linked", self.run_in("/bin/ls", self.path("home/.aws"), log_tag="t1").stdout)
        self.assertIn("MARKER_AWS", self.run_in("/bin/cat", link, log_tag="t1").stdout)
        self.assertEqual(self.run_in("/bin/ln", target, self.path("hard"), log_tag="t1").returncode, 0)
        self.assertEqual(self.run_in("/bin/rm", target, self.path("home/.ssh/id"), log_tag="t1").returncode, 0)

    def clone(self, source, **profile_args):
        code = ("import ctypes, os, sys; libc = ctypes.CDLL(None, use_errno=True); "
                "failed = libc.clonefile(os.fsencode(sys.argv[1]), os.fsencode(sys.argv[2]), 0); "
                "sys.exit(ctypes.get_errno() if failed else 0)")
        copy = self.path("clone-" + str(len(os.listdir(self.dir))))
        return copy, self.run_in(sys.executable, "-c", code, source, copy, **profile_args).returncode

    def test_protected_home_directory_cannot_be_cloned(self):
        self.put("home/.aws/credentials", "MARKER_AWS")
        self.put("home/.aws/sub/credentials", "MARKER_AWS")
        self.make_linked_home()
        for relative in ("home/.aws", "home/.aws/sub", "dotfiles/ssh"):
            copy, code = self.clone(self.path(relative))
            self.assertEqual(code, errno.EPERM, relative)
            self.assertFalse(os.path.exists(copy))
        self.assertEqual(self.clone(self.path("sub"))[1], 0)
        self.assertEqual(self.clone(self.path("home/.aws"), log_tag="t1")[1], 0)

    def test_readable_home_file_can_be_cloned(self):
        copy = self.path("config-copy")
        result = self.run_in("/bin/cp", "-c", self.path("home/.ssh/config"), copy)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(pathlib.Path(copy).read_text(), "MARKER_CONFIG_SSH")

    def make_nested_links(self):
        self.link(self.put("vault/one", "MARKER_ONE"), "home/.ssh/keys/work")
        self.link(self.put("vault/two", "MARKER_TWO"), "home/.ssh/keys/deep/er/work")
        self.link(self.put("vault/three", "MARKER_THREE"), "shared/a/work")
        self.link(self.path("shared"), "home/.ssh/keys/shared")
        self.link(self.put("vault/four", "MARKER_FOUR"), "more/work")
        self.link(self.path("more"), "shared/a/more")
        return {"home/.ssh/keys/work": "MARKER_ONE", "home/.ssh/keys/deep/er/work": "MARKER_TWO",
                "home/.ssh/keys/shared/a/work": "MARKER_THREE", "home/.ssh/keys/shared/a/more/work": "MARKER_FOUR"}

    def test_files_linked_below_a_protected_home_directory_are_denied(self):
        for relative, marker in self.make_nested_links().items():
            for path in (self.path(relative), os.path.realpath(self.path(relative))):
                result = self.run_in("/bin/cat", path)
                self.assertIn("Operation not permitted", result.stderr, relative)
                self.assertNoMarker(result, marker)

    def test_opened_globs_open_files_behind_nested_links(self):
        for relative, marker in self.make_nested_links().items():
            for glob in (self.path("home/.ssh/*"), "*/.ssh/*", os.path.dirname(self.path(relative)) + "/*"):
                self.assertIn(marker, self.run_in("/bin/cat", self.path(relative), opened=[glob]).stdout, glob)
        narrow = [self.path("home/.ssh/keys/deep/*")]
        self.assertNoMarker(self.run_in("/bin/cat", self.path("home/.ssh/keys/work"), opened=narrow), "MARKER_ONE")

    def test_readable_names_behind_nested_links_stay_readable(self):
        self.make_nested_links()
        for number, relative in enumerate(("home/.ssh/keys/work.pub", "shared/a/work.pub", "more/work.pub")):
            self.link(self.put("vault/public%d" % number, "MARKER_PUB"), relative)
        for relative in ("keys/work.pub", "keys/shared/a/work.pub", "keys/shared/a/more/work.pub"):
            self.assertIn("MARKER_PUB", self.run_in("/bin/cat", self.path("home/.ssh/" + relative)).stdout, relative)
        self.assertIn("MARKER_CONFIG_SSH", self.run_in("/bin/cat", self.path("home/.ssh/config")).stdout)

    def test_nested_link_loops_end(self):
        self.make_nested_links()
        self.link(self.path("home/.ssh"), "shared/a/back")
        self.link(".", "home/.ssh/keys/self")
        self.link(self.path("shared"), "more/up")
        self.link("y", "home/.ssh/keys/x")
        self.link("x", "home/.ssh/keys/y")
        self.assertNoMarker(self.run_in("/bin/cat", self.path("vault/four")), "MARKER_FOUR")
        self.assertIn("MARKER_CONFIG_SSH", self.run_in("/bin/cat", self.path("home/.ssh/config")).stdout)

    def test_looped_links_do_not_hide_their_siblings(self):
        targets = [self.put("vault/file%d" % number, "MARKER_SIBLING") for number in range(20)]
        for number, target in enumerate(targets):
            self.link("loop%d" % number, "home/.ssh/keys/loop%d" % number)
            self.link(target, "home/.ssh/keys/work%d" % number)
        self.assertNoMarker(self.run_in("/bin/cat", *targets), "MARKER_SIBLING")

    def test_nested_links_to_home_its_parent_or_a_device_are_not_followed(self):
        plain = self.put("plain", "MARKER_PLAIN")
        self.link(plain, "home/shortcut")
        self.link(plain, "shortcut")
        self.link(self.home, "home/.ssh/keys/home")
        self.link(self.dir, "home/.ssh/keys/up")
        self.link("/dev/null", "home/.ssh/keys/null")
        self.assertIn("MARKER_PLAIN", self.run_in("/bin/cat", plain).stdout)
        self.assertEqual(self.run_in("/bin/cat", "/dev/null").returncode, 0)

    def test_unlistable_subdirectory_adds_nothing(self):
        self.make_nested_links()
        closed = os.path.dirname(self.put("home/.ssh/closed/id", "MARKER_SSH"))
        os.chmod(closed, 0)
        self.addCleanup(os.chmod, closed, 0o700)
        self.assertIn("MARKER_CONTROL", self.run_in("/bin/cat", self.path("control.txt")).stdout)
        self.assertNoMarker(self.run_in("/bin/cat", self.path("vault/one")), "MARKER_ONE")

    def test_parents_of_a_link_target_cannot_be_renamed(self):
        self.put("home/df/work/ssh/id", "MARKER_LINKED_SSH")
        self.put("home/aws/v/credentials", "MARKER_AWS")
        self.link(self.path("home/aws/v/credentials"), "home/.aws/credentials")
        os.rename(self.path("home/.ssh"), self.path("old-ssh"))
        self.link("df/work/ssh", "home/.ssh")
        for relative in ("home/df", "home/df/work", "home/df/work/ssh", "home/aws", "home/aws/v"):
            self.assertNotEqual(self.run_in("/bin/mv", self.path(relative), self.path("home/moved")).returncode, 0)
            self.assertTrue(os.path.isdir(self.path(relative)))
        self.put("home/df/other/file", "x")
        self.assertEqual(self.run_in("/bin/mv", self.path("home/df/other"), self.path("home/free")).returncode, 0)

    def test_opened_glob_resolves_a_symlinked_directory(self):
        os.symlink(self.path("sub"), self.path("sublink"))
        result = self.run_in("/bin/cat", self.path("sub/.env.stage"), opened=[self.path("sublink/*")])
        self.assertIn("MARKER_STAGE", result.stdout)

    def test_non_ascii_home_stays_protected(self):
        for name in ("jos\u00e9", "JOS\u00c9", "jose\u0301"):
            self.home = os.path.join(self.dir, name)
            self.put(name + "/.ssh/id", "MARKER_UNI")
            for spelling in ("jos\u00e9", "JOS\u00c9", "jose\u0301"):
                result = self.run_in("/bin/cat", os.path.join(self.dir, spelling, ".ssh", "id"))
                self.assertNoMarker(result, "MARKER_UNI")

    def test_long_home_path_compiles_and_protects(self):
        self.home = os.path.join(self.dir, *["segment-" + "x" * 20] * 6)
        self.put(os.path.relpath(self.home, self.dir) + "/.ssh/id", "MARKER_LONG")
        self.assertNoMarker(self.run_in("/bin/cat", os.path.join(self.home, ".ssh", "id")), "MARKER_LONG")
        self.assertIn("MARKER_CONTROL", self.run_in("/bin/cat", self.path("control.txt")).stdout)

    def test_parent_of_a_home_path_cannot_be_renamed(self):
        self.put("home/.config/gh/hosts.yml", "MARKER_GH")
        self.assertNotEqual(self.run_in("/bin/mv", self.path("home/.config"), self.path("home/cfg")).returncode, 0)
        self.assertNoMarker(self.run_in("/bin/cat", self.path("home/.config/gh/hosts.yml")), "MARKER_GH")

    def test_directory_named_like_a_secret_file_is_usable(self):
        self.put("venv/.env/bin/tool", "MARKER_TOOL")
        self.assertIn("tool", self.run_in("/bin/ls", self.path("venv/.env/bin")).stdout)
        self.assertEqual(self.run_in("/bin/rm", "-rf", self.path("venv/.env")).returncode, 0)
        self.assertFalse(os.path.exists(self.path("venv/.env")))
        self.assertNoMarker(self.run_in("/bin/cat", self.path(".env")), "MARKER_ENV")

    def test_self_check_rejects_a_failure_that_is_not_a_denial(self):
        tl_home = os.path.join(self.dir, "tl")
        canary = sg.ensure_canary(tl_home)
        os.chmod(canary, 0)
        self.addCleanup(os.chmod, canary, 0o600)
        with mock.patch.object(sg, "build_profile", return_value="(version 1)(allow default)"):
            with self.assertRaisesRegex(sg.GuardError, "failed without a sandbox denial"):
                sg.self_check(self.home, tl_home)

    def test_self_check_names_why_the_control_file_failed(self):
        tl_home = os.path.join(self.dir, "tl")
        control = os.path.join(os.path.dirname(sg.ensure_canary(tl_home)), "control.txt")
        blocked = sg.build_profile(self.home) + "(deny file-read-data (literal " + json.dumps(control) + "))"
        with mock.patch.object(sg, "build_profile", return_value=blocked):
            with self.assertRaisesRegex(sg.GuardError, "sandbox blocked an ordinary file"):
                sg.self_check(self.home, tl_home)
        os.remove(control)
        os.mkdir(control)
        with self.assertRaisesRegex(sg.GuardError, "failed without a sandbox denial"):
            sg.self_check(self.home, tl_home)

    def test_self_check_passes_and_fails(self):
        tl_home = os.path.join(self.dir, "tl")
        self.assertIsNone(sg.self_check(self.home, tl_home))
        with mock.patch.object(sg, "build_profile", return_value="(version 1)(allow default)"):
            with self.assertRaisesRegex(sg.GuardError, "sandbox let a protected file be read"):
                sg.self_check(self.home, tl_home)

    def test_readable_path_that_became_a_link_opens_no_target(self):
        link = self.path("home/.npmrc")
        os.symlink(self.path("home/.ssh/id"), link)
        for path in (link, self.path("home/.ssh/id")):
            self.assertNotIn("MARKER_SSH", self.run_in("/bin/cat", path, readable=[link]).stdout, path)

    def test_opened_npmrc_link_opens_no_other_name(self):
        self.link(self.put("home/vault", "MARKER_VAULT"), "home/.ssh/work")
        for relative in ("home/.npmrc", "home/.ssh/.npmrc"):
            for target in ("home/.ssh/id", "home/vault", "server.key"):
                link = self.link(self.path(target), relative)
                for opened in ([link], [link + "/"], [link + "/."], [self.path("home/.NPMRC")], ["*/.npmrc"]):
                    self.assertNoMarker(self.run_in("/bin/cat", link, opened=opened), "MARKER_SSH", "MARKER_VAULT", "MARKER_KEY")
                os.unlink(link)

    def test_opened_npmrc_link_to_another_npmrc_opens(self):
        link = self.link(self.put("home/dotfiles/.npmrc", "MARKER_DOTFILES"), "home/.npmrc")
        for opened in ([link], ["*/.npmrc"]):
            self.assertIn("MARKER_DOTFILES", self.run_in("/bin/cat", link, opened=opened).stdout)
        below = self.link(self.path("home/dotfiles/.npmrc"), "home/.ssh/.npmrc")
        self.assertIn("MARKER_DOTFILES", self.run_in("/bin/cat", below, opened=[self.path("home/.s*/.npmrc")]).stdout)

    def test_temp_folder_that_became_a_link_opens_no_target(self):
        link = self.link(self.path("home/.ssh"), "t")
        self.assertNoMarker(self.run_in("/bin/cat", self.path("home/.ssh/id"), temp=[link]), "MARKER_SSH")

    def test_opened_home_folder_opens_no_file_that_another_rule_protects(self):
        self.put("home/.aws/credentials", "MARKER_AWS")
        self.link(self.put("home/vault/aws", "MARKER_VAULT"), "home/.aws/linked")
        markers = ("MARKER_AWS", "MARKER_VAULT", "MARKER_ENV", "MARKER_STAGE", "MARKER_KEY", "MARKER_SSH")
        ssh, gh = self.path("home/.ssh/*"), self.path("home/.config/gh/hosts.yml")
        for relative, opened, target, below in (
                ("home/.ssh/x", ssh, "home/.aws/credentials", ""), ("home/.ssh/x", ssh, "home/vault/aws", ""),
                ("home/.ssh/x", ssh, ".env", ""), ("home/.ssh/x", ssh, "server.key", ""),
                ("home/.ssh/d", ssh, "home/.aws", "/credentials"), ("home/.ssh/d", ssh, "sub", "/.env.stage"),
                ("home/.config/gh/hosts.yml", gh, "home/.ssh/id", ""), ("home/.config/gh/hosts.yml", gh, ".env", "")):
            link = self.link(self.path(target), relative)
            self.assertNoMarker(self.run_in("/bin/cat", link + below, opened=[opened]), *markers)
            os.unlink(link)

    def test_opened_home_folder_that_is_a_link_opens_no_other_protected_folder(self):
        self.put("home/.aws/credentials", "MARKER_AWS")
        os.rename(self.path("home/.ssh"), self.path("old-ssh"))
        for target, name in (("home/.aws", "credentials"), ("sub", ".env.stage")):
            link = self.link(self.path(target), "home/.ssh")
            result = self.run_in("/bin/cat", os.path.join(link, name), opened=[link + "/*"])
            self.assertNoMarker(result, "MARKER_AWS", "MARKER_STAGE")
            os.unlink(link)

    def test_opened_home_folder_keeps_its_own_files_with_protected_names(self):
        for relative in ("home/.ssh/work.pem", "home/.ssh/keys/work.key"):
            path = self.put(relative, "MARKER_WORK")
            self.assertIn("MARKER_WORK", self.run_in("/bin/cat", path, opened=[self.path("home/.ssh/*")]).stdout)

    def test_opened_home_row_that_opens_nothing_leaves_other_files_readable(self):
        row = self.link(self.path("home/.ssh/id"), "home/.ssh/.npmrc")
        self.assertIn("MARKER_CONTROL", self.run_in("/bin/cat", self.path("control.txt"), opened=[row]).stdout)

    def test_opened_home_folder_is_known_by_every_spelling(self):
        self.put("home/.aws/credentials", "MARKER_AWS")
        link = self.link(self.path("home/.aws/credentials"), "home/.ssh/x")
        linked = self.link(self.path("home"), "linked-home")
        other = self.link(self.path("home"), "other-home")
        for home in (self.home, linked, "/" + linked, linked + "/.", self.path("missing/../home")):
            for opened in (home + "/.ssh/*", "/" + home + "/.ssh/*", other + "/.ssh/*", self.path("home/.ssh/*"),
                           self.path("home/.SSH/x"), self.path("home//.ssh/x"), self.path("home/.aws/../.ssh/*"),
                           self.path("home/missing/../.ssh/*"), self.path("home/.ssh/../.ssh/x"),
                           DATA + self.path("home/.ssh/x")):
                profile = sg.build_profile(home, opened=[opened])
                result = subprocess.run(sg.wrap(["/bin/cat", link], profile), capture_output=True, text=True)
                self.assertNoMarker(result, "MARKER_AWS")

    def test_opened_home_file_is_known_with_dots_in_its_path(self):
        link = self.link(self.path("home/.ssh/id"), "home/.config/gh/hosts.yml")
        for row in ("home/.config/gh/../gh/hosts.yml", "home/.config/./gh//hosts.yml", "home/.config/x/../gh/hosts.yml"):
            self.assertNoMarker(self.run_in("/bin/cat", link, opened=[self.path(row)]), "MARKER_SSH")

    def test_opened_row_that_only_passes_a_home_folder_keeps_its_file_open(self):
        path = self.put("home/proj/server.pem", "MARKER_PROJ")
        for row in ("home/proj/server.pem", "home/.ssh/../proj/server.pem"):
            self.assertIn("MARKER_PROJ", self.run_in("/bin/cat", path, opened=[self.path(row)]).stdout, row)

    def test_opened_home_folder_is_known_in_another_unicode_form(self):
        self.home = os.path.join(self.dir, "jos\u00e9")
        self.put("jos\u00e9/.aws/credentials", "MARKER_AWS")
        link = self.link(self.path("jos\u00e9/.aws/credentials"), "jos\u00e9/.ssh/x")
        self.assertNoMarker(self.run_in("/bin/cat", link, opened=[self.path("jose\u0301/.ssh/x")]), "MARKER_AWS")

    def test_opened_home_folder_link_to_a_readable_name_opens(self):
        for relative in ("certs/cacert.pem", "app/node_modules/p/test.key", "profile/sessions/123." + HEX + ".key"):
            link = self.link(self.put(relative, "MARKER_READABLE"), "home/.ssh/x")
            result = self.run_in("/bin/cat", link, opened=[self.path("home/.ssh/*")])
            self.assertIn("MARKER_READABLE", result.stdout, relative)
            os.unlink(link)

    def test_repeated_link_targets_appear_once_in_the_condition(self):
        target = self.put("home/vault/aws", "MARKER_VAULT")
        for number in range(20):
            self.link(target, "home/.aws/linked%d" % number)
        plain = sg.build_profile(self.home).count("home/vault/aws")
        paths = [self.path("home/.ssh/" + name) for name in ("*", "id", "config")]
        opened = sg.build_profile(self.home, opened=paths).count("home/vault/aws")
        self.assertEqual(opened - plain, 1)


if __name__ == "__main__":
    unittest.main()
