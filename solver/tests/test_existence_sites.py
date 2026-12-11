# 존재 검사 지점 고정 가드 — engine/·solver/ 의 (시험 아닌) 모듈에서 파일 존재·목록 검사 호출 지점을 AST 로 모아, 검토된 목록과 다르면 빨강 (closure split, directing 12-12)
"""The oracle's narrowed engine check rests on «the oracle reads no engine file outside the traced list». An existence
check (exists, is_file, is_dir, stat, listdir, scandir, glob, iterdir, or an `except FileNotFoundError`) can turn an
answer into a refusal without an open. The survey of 12-12 (oracle_trace's probe capture over the 9 runs) found every
such check on an engine/ path either followed by an open of that path when present (seen by the hook) or testing a
listed, tracked path (a deletion shows as a work-tree reason). This guard pins the reviewed call sites: a new one turns
red until it is reviewed the same way and solver/tests/existence_sites.txt is regenerated with --write.

Limit: static. It sees a call site, not the path it tests, so it catches «a new existence check», not «a check on an
unlisted path»; that half is the trace. Calls through an alias (e.g. `ex = p.exists; ex()`) are not seen."""
import ast
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PIN = Path(__file__).with_name("existence_sites.txt")
METHODS = {"exists", "is_file", "is_dir", "stat", "lstat", "listdir", "scandir", "glob", "rglob", "iterdir",
           "isfile", "isdir", "walk"}


def _files():
    for d in ("engine", "solver"):
        for p in sorted((REPO / d).rglob("*.py")):
            rel = p.relative_to(REPO).as_posix()
            if "/tests/" in rel or "/test_" in rel or p.name.startswith("test_") or "/tools/" in rel or "/.venv" in rel:
                continue
            yield rel, p.read_text(encoding="utf-8")


def sites(files) -> list:
    """Sorted «file · function · kind · count» lines."""
    out = {}
    for rel, src in files:
        tree = ast.parse(src)
        stack = []

        def visit(n):
            pushed = isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            if pushed:
                stack.append(n.name)
            kind = None
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in METHODS:
                kind = n.func.attr
            elif isinstance(n, ast.ExceptHandler) and n.type is not None:
                names = [ast.unparse(t) for t in (n.type.elts if isinstance(n.type, ast.Tuple) else [n.type])]
                if any(x.split(".")[-1] in ("FileNotFoundError", "IsADirectoryError", "NotADirectoryError") for x in names):
                    kind = "except FileNotFoundError"
            if kind:
                k = (rel, ".".join(stack) or "<module>", kind)
                out[k] = out.get(k, 0) + 1
            for c in ast.iter_child_nodes(n):
                visit(c)
            if pushed:
                stack.pop()
        visit(tree)
    return [f"{f} · {fn} · {k} · {c}" for (f, fn, k), c in sorted(out.items())]


class ExistenceSites(unittest.TestCase):
    def test_sites_match_the_reviewed_pin(self):
        got = sites(_files())
        pinned = [x for x in PIN.read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
        new, gone = sorted(set(got) - set(pinned)), sorted(set(pinned) - set(got))
        self.assertEqual((new, gone), ([], []), "existence-check sites changed: review each new one against the "
                         "oracle's traced list (oracle_trace probe capture), then regenerate with --write")

    def test_plant_a_new_check_is_seen(self):
        base = sites([("engine/x.py", "def f(p):\n    return p.read_text()\n")])
        planted = sites([("engine/x.py", "def f(p):\n    if not p.exists():\n        return None\n    return p.read_text()\n")])
        self.assertEqual(base, [])
        self.assertEqual(planted, ["engine/x.py · f · exists · 1"])

    def test_plant_removed_site_is_red(self):
        """A pinned site that disappears from the source is a difference too (r2 n2): the pin minus the scan is «gone»."""
        pinned = sites([("engine/x.py", "def f(p):\n    return p.exists()\n")])
        now = sites([("engine/x.py", "def f(p):\n    return True\n")])
        self.assertEqual(sorted(set(pinned) - set(now)), ["engine/x.py · f · exists · 1"])
        real = [x for x in PIN.read_text(encoding="utf-8").splitlines() if x and not x.startswith("#")]
        scan_without_one = sites(_files())[1:]                                 # the real scan with one site removed
        self.assertEqual(len(set(real) - set(scan_without_one)), 1)

    def test_plant_except_filenotfound_is_seen(self):
        got = sites([("solver/y.py", "def g(p):\n    try:\n        return open(p).read()\n    except FileNotFoundError:\n        return None\n")])
        self.assertEqual(got, ["solver/y.py · g · except FileNotFoundError · 1"])


if __name__ == "__main__":
    if "--write" in sys.argv:
        PIN.write_text("# 검토된 존재 검사 지점 (test_existence_sites.py --write 로 생성; 손으로 고치지 않음)\n"
                       + "\n".join(sites(_files())) + "\n", encoding="utf-8")
        raise SystemExit(0)
    unittest.main()
