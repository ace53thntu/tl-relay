import os
import pathlib
import tempfile
import unittest

import fixture
from runtime import shell_git


def calls(command, cwd="/w", environ=None):
    return [(c.cwd, c.options, c.args) for c in shell_git.git_calls(command, cwd, environ or {})]


class GitCalls(unittest.TestCase):
    def test_a_plain_command_runs_in_the_current_folder(self):
        self.assertEqual(calls("git stash push -m 'a b'"), [("/w", (), ("stash", "push", "-m", "a b"))])

    def test_cd_moves_the_commands_after_it(self):
        self.assertEqual(calls("cd /hub && git stash; cd sub; git status"),
                         [("/hub", (), ("stash",)), ("/hub/sub", (), ("status",))])

    def test_cd_in_a_subshell_ends_with_the_subshell(self):
        self.assertEqual(calls("(cd /hub && git log); git stash"), [("/hub", (), ("log",)), ("/w", (), ("stash",))])
        self.assertEqual(calls("R=$(cd /hub && pwd); git stash"), [("/w", (), ("stash",))])

    def test_cd_skips_its_options_and_goes_home_alone(self):
        self.assertEqual(calls("cd -P /hub && git stash"), [("/hub", (), ("stash",))])
        self.assertEqual(calls("builtin cd -- /hub && git stash"), [("/hub", (), ("stash",))])
        self.assertEqual(calls("cd; git stash"), [(os.path.expanduser("~"), (), ("stash",))])

    def test_a_closing_bracket_of_a_case_ends_the_command(self):
        self.assertEqual(calls("case x in x) git stash;; esac; git log"), [("/w", (), ("stash",)), ("/w", (), ("log",))])

    def test_a_folder_that_cannot_be_known_is_none(self):
        self.assertEqual(calls("cd - && git stash"), [(None, (), ("stash",))])
        self.assertEqual(calls("cd $UNSET && git stash"), [(None, (), ("stash",))])

    def test_a_variable_in_the_folder_is_replaced(self):
        self.assertEqual(calls('K=/hub; git -C "$K/sub" stash'), [("/w", ("-C", "/hub/sub"), ("stash",))])
        self.assertEqual(calls("export K=/hub\ngit -C ${K} stash"), [("/w", ("-C", "/hub"), ("stash",))])
        self.assertEqual(calls("git -C $K stash", environ={"K": "/hub"}), [("/w", ("-C", "/hub"), ("stash",))])
        self.assertEqual(calls("A=/tree B=$A/hub; git -C $B commit"), [("/w", ("-C", "/tree/hub"), ("commit",))])

    def test_a_variable_that_changes_later_is_unknown(self):
        for text in ("H=/hub; for H in /tree; do git -C $H commit; done", "H=/hub; read -r H; git -C $H commit",
                     "H=/hub; H+=/sub; git -C $H commit", "H=/hub; unset H; git -C $H commit"):
            with self.subTest(text=text):
                self.assertEqual([(c, shell_git.unknown(o[1])) for c, o, _ in calls(text)], [("/w", True)])

    def test_a_tilde_is_the_home_folder(self):
        home = os.path.expanduser("~/hub")
        self.assertEqual(calls("K=~/hub; git -C $K stash; git -C ~/hub stash; cd ~/hub; git stash"),
                         [("/w", ("-C", home), ("stash",)), ("/w", ("-C", home), ("stash",)), (home, (), ("stash",))])

    def test_an_unknown_variable_stays_in_the_option(self):
        self.assertEqual(calls("git -C $K stash"), [("/w", ("-C", "$K"), ("stash",))])
        self.assertTrue(shell_git.unknown("$K"))
        self.assertFalse(shell_git.unknown("/hub"))

    def test_only_the_options_that_choose_the_folder_are_kept(self):
        self.assertEqual(calls("git --no-pager -c user.name=A --git-dir=/hub/.git --work-tree /hub commit -m x"),
                         [("/w", ("--git-dir=/hub/.git", "--work-tree", "/hub"), ("commit", "-m", "x"))])

    def test_the_git_variables_that_choose_the_folder_are_kept(self):
        found = shell_git.git_calls("GH_TOKEN=x GIT_AUTHOR_DATE=$D GIT_DIR=/hub/.git git commit", "/w", {})
        self.assertEqual([(c.env, c.args) for c in found], [({"GIT_DIR": "/hub/.git"}, ("commit",))])
        found = shell_git.git_calls("export GIT_DIR=/hub/.git GIT_WORK_TREE=/hub; git commit", "/w", {})
        self.assertEqual([c.env for c in found], [{"GIT_DIR": "/hub/.git", "GIT_WORK_TREE": "/hub"}])
        found = shell_git.git_calls("env GIT_DIR=/hub/.git git commit; (export GIT_DIR=/x; git log); git add a", "/w", {})
        self.assertEqual([c.env for c in found], [{"GIT_DIR": "/hub/.git"}, {"GIT_DIR": "/x"}, {}])

    def test_an_absolute_folder_needs_no_current_folder(self):
        self.assertEqual(calls('cd "$(date)"; git -C /tree commit; git -C sub commit'),
                         [("/", ("-C", "/tree"), ("commit",)), (None, ("-C", "sub"), ("commit",))])

    def test_pwd_is_the_folder_after_cd(self):
        self.assertEqual(calls('cd /hub && git -C "$PWD" stash', environ={"PWD": "/w"}),
                         [("/hub", ("-C", "/hub"), ("stash",))])
        self.assertEqual(calls("cd $OLDPWD && git stash", environ={"OLDPWD": "/w"}), [(None, (), ("stash",))])

    def test_a_sourced_script_sets_variables(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("env.sh", "secrets.txt"):
                (pathlib.Path(tmp) / name).write_text("ROOT=/trees\nexport K=$ROOT/hub\n")
            self.assertEqual(calls('. ./env.sh; git -C "$K" commit', cwd=tmp), [(tmp, ("-C", "/trees/hub"), ("commit",))])
            self.assertEqual(calls('. ./secrets.txt; git -C "$K" commit', cwd=tmp), [(tmp, ("-C", "$K"), ("commit",))])
            self.assertEqual(calls("source none.sh; git stash", cwd=tmp), [(tmp, (), ("stash",))])
            os.mkdir(os.path.join(tmp, "folder.sh"))
            self.assertEqual(calls(". ./folder.sh; git stash", cwd=tmp), [(tmp, (), ("stash",))])

    def test_keywords_and_runners_before_git_are_skipped(self):
        self.assertEqual(calls("if ! git diff --quiet; then nice -n 19 git stash; fi"),
                         [("/w", (), ("diff", "--quiet")), ("/w", (), ("stash",))])
        self.assertEqual(calls("git diff --name-only | xargs git checkout --")[1], ("/w", (), ("checkout", "--", "$")))
        self.assertEqual(calls("nice -n 19 node x.js; git stash"), [("/w", (), ("stash",))])

    def test_redirections_are_not_arguments(self):
        self.assertEqual(calls("git stash list 2>&1 >/dev/null | head -3"), [("/w", (), ("stash", "list"))])

    def test_text_in_a_heredoc_a_comment_or_quotes_is_no_command(self):
        self.assertEqual(calls("cat > /tmp/x <<'E'\ngit stash\nE\ngit log"), [("/w", (), ("log",))])
        self.assertEqual(calls("cat <<\\EOF\ndon't git stash\nEOF\ngit log"), [("/w", (), ("log",))])
        self.assertEqual(calls("cat <<'END-X' | sh\ndon't\nEND-X\ngit log"), [("/w", (), ("log",))])
        self.assertEqual(calls("ls # don't git stash\necho 'git stash' && git log"), [("/w", (), ("log",))])

    def test_an_escaped_quote_does_not_open_a_string(self):
        self.assertEqual(calls("git commit -m 'don'\\''t use #12'"), [("/w", (), ("commit", "-m", "don't use #12"))])

    def test_apostrophes_in_two_comments_hide_no_command(self):
        self.assertEqual(calls("# don't touch\ngit stash\n# it's done"), [("/w", (), ("stash",))])
        self.assertEqual(calls("cd /hub # don't\ncd /tree # it's here\ngit commit"), [("/tree", (), ("commit",))])

    def test_a_folder_with_a_space_and_a_line_continuation(self):
        self.assertEqual(calls('cd "/my hub" && git \\\n  stash'), [("/my hub", (), ("stash",))])

    def test_a_command_substitution_is_read(self):
        self.assertEqual(calls("x=$(git -C /hub stash)"), [("/w", ("-C", "/hub"), ("stash",))])
        self.assertEqual(calls("git -C $(pwd) stash"), [("/w", ("-C", "$"), ("stash",))])

    def test_a_folder_from_mktemp_is_known_to_be_new(self):
        first = calls("T=$(mktemp -d); git -C $T commit")
        second = calls('T="$(mktemp -d /tmp/x.XXXX)" && git -C "$T" commit')
        self.assertEqual([len(first), len(second)], [1, 1])
        self.assertFalse(shell_git.unknown(first[0][1][1] + second[0][1][1]))

    def test_unbalanced_quotes_raise_a_value_error(self):
        with self.assertRaises(ValueError):
            shell_git.git_calls("git commit -m 'x", "/w", {})


class ShellText(unittest.TestCase):
    def check(self, cases):
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(calls(text), expected)

    def check_unknown_folder(self, *texts):
        for text in texts:
            with self.subTest(text=text):
                self.assertEqual([shell_git.unknown(o[1]) for _, o, a in calls(text) if a[0] in ("stash", "commit")], [True])

    def test_an_empty_argument_stays(self):
        self.check({"git -C '' stash": [("/w", ("-C", ""), ("stash",))],
                    "git commit -m '' -a": [("/w", (), ("commit", "-m", "", "-a"))]})

    def test_an_assignment_before_a_builtin_does_not_hide_it(self):
        self.check({"X=1 export K=/hub; git -C $K stash": [("/w", ("-C", "/hub"), ("stash",))],
                    "X=1 cd /hub; git stash": [("/hub", (), ("stash",))]})
        self.check_unknown_folder("K=/hub; while IFS= read -r K; do git -C $K stash; done < f", "H=/a; read -r -d '' H; git -C $H stash")
        found = shell_git.git_calls("GIT_DIR=/hub/.git command git commit; env GIT_DIR=/srv/git git commit", "/w", {})
        self.assertEqual([(c.env, c.args) for c in found], [({"GIT_DIR": "/hub/.git"}, ("commit",)), ({"GIT_DIR": "/srv/git"}, ("commit",))])

    def test_the_output_of_a_substitution_is_unknown(self):
        self.check_unknown_folder("K=/a; K=$(pwd)/hub; git -C $K stash", "K=/a; K=`pwd`; git -C $K commit", "K=/tree; K=(/hub); git -C $K stash",
                                  "K=/hub; git -C $(pwd)K stash", "git -C $(pwd)/sub stash", 'git -C "$(pwd)/sub" stash')
        self.check({"hub=/tree; cd $(base)hub && git stash": [(None, (), ("stash",))]})

    def test_a_substitution_in_quotes_or_backticks_is_read(self):
        self.check({'OUT="$(git -C /hub stash 2>&1)"': [("/w", ("-C", "/hub"), ("stash",))],
                    'OUT="$(cd /hub && git stash)"; git log': [("/hub", (), ("stash",)), ("/w", (), ("log",))],
                    "OUT=`cd /hub; git stash 2>&1`; git log": [("/hub", (), ("stash",)), ("/w", (), ("log",))],
                    "diff <(git -C /hub stash) f": [("/w", ("-C", "/hub"), ("stash",))],
                    'echo "$(echo "it\'s done")"; git stash': [("/w", (), ("stash",))]})

    def test_an_operator_in_quotes_is_text(self):
        self.check({"tr -d '>' ; git stash": [("/w", (), ("stash",))],
                    "git diff | grep '>'; cd /hub && git stash": [("/w", (), ("diff",)), ("/hub", (), ("stash",))],
                    "(cd /tree && grep ')' f; git commit)": [("/tree", (), ("commit",))],
                    "find . -exec ls {} \\; ; git stash": [("/w", (), ("stash",))],
                    "git commit -m '(a) | b; c'": [("/w", (), ("commit", "-m", "(a) | b; c"))]})

    def test_a_heredoc_needs_a_real_operator_and_a_closing_line(self):
        self.check({"echo $((1<<2)); git log\ngit stash": [("/w", (), ("log",)), ("/w", (), ("stash",))],
                    "# see <<EOF\ngit stash\ncat <<EOF\nx\nEOF\ngit log": [("/w", (), ("stash",)), ("/w", (), ("log",))],
                    "echo 'use <<EOF here'\ngit stash\ncat <<EOF > f\nbody\nEOF\ngit log": [("/w", (), ("stash",)), ("/w", (), ("log",))],
                    "echo $((1<<2)); cat <<EOF > f\ngit stash\nEOF\ngit log": [("/w", (), ("log",))],
                    "cat <<A <<-B\ngit stash\nA\n\tgit stash\n\tB\ngit log": [("/w", (), ("log",))],
                    "cat <<E\\F\ndon't\nEF\ngit log": [("/w", (), ("log",))],
                    "grep x <<< 'git stash'; git log": [("/w", (), ("log",))]})

    def test_a_heredoc_in_a_quoted_substitution_is_text(self):
        for body in ("fix \"don't\" case", 'say "hi there; git stash" now', "a ) b"):
            with self.subTest(body=body):
                found = calls("git commit -m \"$(cat <<'EOF'\n%s\nEOF\n)\" && git push" % body)
                self.assertEqual([a[0] for _, _, a in found], ["commit", "push"])

    def test_mktemp_with_a_substitution_inside(self):
        found = calls('T=$(mktemp -d "$(pwd)/x"); git -C $T commit')
        self.assertEqual([(shell_git.unknown(o[1]), a) for _, o, a in found], [(False, ("commit",))])
        self.check({"T=$(mktemp -d && git -C /hub stash)": [("/w", ("-C", "/hub"), ("stash",))]})

    def test_words_that_look_like_comments_or_redirections(self):
        self.check({"url=$(base)#frag; git stash": [("/w", (), ("stash",))], "# note \\\ngit stash": [("/w", (), ("stash",))],
                    "git branch >| /tmp/out": [("/w", (), ("branch",))], "git stash &>/dev/null": [("/w", (), ("stash",))],
                    "git stash drop 1 > /tmp/out": [("/w", (), ("stash", "drop", "1"))],
                    "sudo xargs git checkout --": [("/w", (), ("checkout", "--", "$"))]})

    def test_a_multi_line_assignment_is_seen_as_an_assignment(self):
        self.check({'MSG="a\nb" git -C /hub commit -m "$MSG"': [("/w", ("-C", "/hub"), ("commit", "-m", "$MSG"))],
                    "K=/tree; K='/a\n/b'; git -C $K commit": [("/w", ("-C", "/a\n/b"), ("commit",))]})

    def test_a_substitution_in_a_redirection_is_read(self):
        self.check({"while read -r f; do echo $f; done < <(git -C /hub stash)":
                       [("/w", ("-C", "/hub"), ("stash",))],
                    'cat <<< "$(git -C /hub stash pop)"': [("/w", ("-C", "/hub"), ("stash", "pop"))],
                    "< <(cd /hub && git stash); git log": [("/hub", (), ("stash",)), ("/w", (), ("log",))],
                    'git log > "$(date)"': [("/w", (), ("log",))]})

    def test_a_git_command_in_a_variable_is_read(self):
        self.check({'G="git -C /hub"; $G stash': [("/w", ("-C", "/hub"), ("stash",))],
                    'O="-C /hub"; git $O reset --hard': [("/w", ("-C", "/hub"), ("reset", "--hard"))],
                    'M="a b"; git commit -m "$M"': [("/w", (), ("commit", "-m", "a b"))],
                    'K="/my hub"; git -C $K stash': [("/w", ("-C", "/my hub"), ("stash",))]})

    def test_an_arrow_and_a_bracket_in_quotes_are_text(self):
        self.check({'echo "a >( b"; git -C /hub stash; echo "c )"': [("/w", ("-C", "/hub"), ("stash",))]})

    def test_a_runner_with_a_path_is_skipped(self):
        self.check({"/usr/bin/env git -C /hub stash": [("/w", ("-C", "/hub"), ("stash",))]})

    def test_the_array_of_read_is_unknown(self):
        self.check_unknown_folder("K=/a; read -a K; git -C $K stash")

    def test_a_sourced_script_that_cannot_be_parsed_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            (pathlib.Path(tmp) / "x.sh").write_text("echo 'x\n")
            self.assertEqual(calls(". ./x.sh; git -C /tree commit", cwd=tmp), [(tmp, ("-C", "/tree"), ("commit",))])


if __name__ == "__main__":
    unittest.main()
