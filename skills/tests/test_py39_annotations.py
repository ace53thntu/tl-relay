import ast, pathlib, tempfile, unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def has_future_annotations(tree):
    body = list(tree.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    for node in body:
        if not (isinstance(node, ast.ImportFrom) and node.module == "__future__"):
            return False
        if any(alias.name == "annotations" for alias in node.names):
            return True
    return False


def annotations(tree):
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = node.args
            every = args.posonlyargs + args.args + args.kwonlyargs
            every += [a for a in (args.vararg, args.kwarg) if a is not None]
            for arg in every:
                if arg.annotation is not None:
                    yield arg.annotation
            if node.returns is not None:
                yield node.returns
        elif isinstance(node, ast.AnnAssign):
            yield node.annotation


def is_union(annotation):
    return any(
        isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr)
        for node in ast.walk(annotation)
    )


def offenders(root):
    found = []
    for top in ("skills", "maintainer"):
        for path in (root / top).rglob("*.py"):
            if any(part.startswith(".venv") or part == "__pycache__" for part in path.relative_to(root).parts):
                continue
            rel = path.relative_to(root).as_posix()
            try:
                tree = ast.parse(path.read_bytes(), filename=str(path))
            except (SyntaxError, ValueError):
                found.append(rel + ":syntax")
                continue
            if has_future_annotations(tree):
                continue
            found.extend("%s:%d" % (rel, a.lineno) for a in annotations(tree) if is_union(a))
    return sorted(found)


class UnionAnnotationTest(unittest.TestCase):
    def test_no_runtime_union_annotations(self):
        self.assertEqual(offenders(ROOT), [])

    def test_flags_a_union_without_future_and_passes_with_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            (base / "skills").mkdir()
            (base / "skills" / "bad.py").write_text("def f(x: int | None) -> str | None:\n    y: list[int] | None = None\n")
            (base / "skills" / "good.py").write_text("from __future__ import annotations\ndef f(x: int | None): pass\n")
            (base / "skills" / "plain.py").write_text("def f(x, y=1 | 2): pass\n")
            (base / "skills" / "broken.py").write_text("def f(:\n")
            (base / "skills" / ".venv" / "lib").mkdir(parents=True)
            (base / "skills" / ".venv" / "lib" / "x.py").write_text("def f(x: int | None): pass\n")
            (base / "skills" / "late.py").write_text("import os\nfrom __future__ import annotations\ndef f(x: int | None): pass\n")
            (base / "skills" / "utf8.py").write_bytes('s = "\u00e9"\ndef f(x: int | None): pass\n'.encode("utf-8"))
            self.assertEqual(offenders(base),
                             ["skills/bad.py:1", "skills/bad.py:1", "skills/bad.py:2", "skills/broken.py:syntax",
                              "skills/late.py:3", "skills/utf8.py:2"])
