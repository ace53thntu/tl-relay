import importlib.util, pathlib, time, unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "run-plan" / "scripts" / "secret_guard_shape.py"
spec = importlib.util.spec_from_file_location("secret_guard_shape", SCRIPT)
shape = importlib.util.module_from_spec(spec); spec.loader.exec_module(shape)


CASES = (
    ("cd /work/app && git fetch origin | tail -3", "cd _ && git fetch _ | tail _"),
    ("# sync\nfor r in a b; do git -C $r pull; done", "for _ ; do git _ pull ; done"),
    ('API_TOKEN=hunter2 curl -H "x: y" https://host', "_ curl _"),
    ('git push origin "$(cat name.txt)"', "git push _ …"),
    ("GH_TOKEN=$(gh auth token -u acct) gh pr view 5", "_ gh pr _"),
    ("if git fetch; then\n  echo hunter2\nfi\nls", "if git fetch ; then echo _ ; fi ; ls"),
    ("{ ls; } | tail -3", "{ ls ; } | tail _"),
    ("ls > hunter2 2>&1; ~/bin/tool hunter2", "ls > _ >& _ ; tool _"),
    ("diff <(cat a) <(cat b)", "diff <( cat _ ) <( cat _ )"),
    ('echo "${HOME}/x" $1 $?', "echo _"),
    ("a \\\n  hunter2", "a _"),
    ("mysql -phunter2 db", "mysql _"),
    ("git -c a.b=hunter2 push", "git _ push"),
    ("git commit -m hunter2", "git commit _"),
    ("npm --token hunter2 publish", "npm _"),
    ('"my hunter2" x', "_"),
    ('X="a\\" hunter2 b" curl', "_ curl"),
    ("X=my\\ hunter2 curl", "_ curl"),
    ("X=(hunter2 a) curl", "_ …"),
    ("X=`echo hunter2` curl", "…"),
    ("X=${Y:-hunter2} curl", "…"),
    ("X=$'a\\'b hunter2 c' cat", "…"),
    ('X="abc hunter2', "…"),
    ('hunter2"$(x)"', "…"),
    ("cat <<'EOF'\nhunter2\nEOF", "cat …"),
    ("cat <<< hunter2", "cat …"),
    ("case hunter2 in hunter2) ls;; esac", "case …"),
    ("[[ a && hunter2 ]] && ls", "[[ …"),
    ("((hunter2)) && ls", "…"),
    ("f() { echo hunter2; }", "f …"),
    ("diff <(cat a) hunter2", "diff <( cat _ ) _"),
    ("ls (foo|hunter2).txt", "ls …"),
    ("for x (hunter2 b) echo $x", "for _ …"),
    ("X=abc\\\nhunter2 curl", "…"),
    ("X=a\rhunter2 curl", "_ …"),
    ("time [[ a && hunter2 ]]", "time [[ …"),
    ("time case x in\nhunter2) ls;;\nesac", "time case …"),
    ("cat <\\\n<EOF\nhunter2\nEOF", "cat …"),
    ("mysql -u root \\ \n  -phunter2 db", "mysql _ ; _"),
    ("mysql -u root \\ \r\n  -phunter2 db", "mysql _ ; _"),
    ("mysql -u root\n# c\n-phunter2 db", "mysql _ ; _"),
    ("mysql -u root;\t+hunter2 x", "mysql _ ; _"),
    ("ls log<1-9>(foo|hunter2)", "ls _ …"),
    ("mysql -u root \\ \n  -p/hunter2 db", "mysql _ ; _"),
    ("mysql \\ \n -pabc/hunter2 x", "mysql _ ; _"),
    ("curl \\ \n  -o/work/hunter2 x", "curl _ ; _"),
    ("x \\ \n +x/hunter2", "x _ ; _"),
    ("ls log<1-9>#x 'foo\nhunter2 b'", "ls _ …"),
    ('ls <->#x "a\nhunter2 b"', "ls …"),
    ('ls <1-9>#x "a\nhunter2 b"', "ls …"),
    ("(ls)#x 'foo\nhunter2 b'", "( ls ) …"),
    ("diff <(cat a)\\\n#x 'foo\nhunter2 b'", "diff <( cat _ ) …"),
    ("declare X[1&hunter2 ]=v", "declare …"),
    ("X[1&hunter2 ]=v a", "…"),
    ("X[my|hunter2 k]=v", "…"),
    ("ls; #hunter2", "ls ;"),
    ("ls &#hunter2\npwd", "ls & pwd"),
    ("[ -f x ] && ls", "_ && ls"),
    ("() { echo a; }", "…"),
    ("ls >|(a|hunter2)", "ls …"),
    ("cat <>(hunter2)", "cat …"),
    ("ls a>(hunter2)", "ls _ …"),
    ("cat < <(a)", "cat < <( a )"),
    ("diff <(cat a)#x 'foo\nhunter2 b'", "diff <( cat _ ) …"),
    ("diff <(cat a)\\\n\\\n#x 'foo\nhunter2 b'", "diff <( cat _ ) …"),
    ("diff <(cat a) # x\nls", "diff <( cat _ ) ; ls"),
    ("echo hi >\\\n| hunter2", "echo _ …"),
    ("echo hi >\\\n& hunter2", "echo _ …"),
    ("echo hi 2>\\\n hunter2", "echo _ …"),
    ("X= (hunter2 a) curl", "_ …"),
    ("X=\t(hunter2 a) curl", "_ …"),
    ("X=/work\ncurl https://host", "_ ; curl _"),
    ("X=/work\r\ncurl hunter2", "_ ; curl _"),
    ("then\nls", "then ls"),
    ("echo $$'it\\'s; hunter2 c'", "echo …"),
    ("echo $${X:-a; hunter2 b}", "echo …"),
    ("ls log.$$", "ls …"),
    ("function f { echo a; }", "function …"),
    ("# hunter2", ""),
    ("", ""),
)


class ShapeTest(unittest.TestCase):
    def test_shapes(self):
        for command, expected in CASES:
            with self.subTest(command=command):
                self.assertEqual(shape.command_shape(command), expected)

    def test_long_command_is_cut(self):
        result = shape.command_shape("echo a; " * 100)
        self.assertEqual(len(result), 200)
        self.assertTrue(result.endswith(shape.CUT))

    def test_shape_cut_at_limit_is_marked(self):
        result = shape.command_shape("echo a; " * 22 + "ls && rm -rf x")
        self.assertEqual(len(result), 200)
        self.assertTrue(result.endswith(shape.CUT))

    def test_large_input_ends_quickly(self):
        for command in ("x '" + "a" * 200000 + "'", 'x "' + "a" * 200000, "x " + "a" * 200000 + "`",
                        "#\n" * 100000, "\\\n" * 100000 + "#", "X=1\n" * 60000,
                        "x " + "$a" * 50000, 'x "' + "$abcdef " * 5000 + '$(y)"', 'x "' + "$abcdef " * 5000):
            started = time.perf_counter()
            shape.command_shape(command)
            self.assertLess(time.perf_counter() - started, 0.5)



if __name__ == "__main__":
    unittest.main()
