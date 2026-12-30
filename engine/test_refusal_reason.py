# 까닭을 안 보는 거절 줄을 시험 글에서 찾는 정적 가드 — 허용 목록은 비어 있고, 새로 생기면 빨강 (보드 2-83)
"""A line that passes on any refusal hides a refusal for the wrong reason. This reads the text of every test under engine/ and
solver/ and is red on three shapes. The allow-list is empty: mend the line with `refused_for`, or with the solver tests'
`refused`, which asks for the id.

  bare      a pass condition, or one «or» branch of it, that holds nothing but «it was refused»
  instance  assertIsInstance(x, Refusal) in a function that never looks at a refusal's id, evidence, text or kind
  not-this  assertNotEqual(x.kind | x.id | a rule, "word") where the function asks nothing else of x

A helper that asks for a refusal and hands it back is left alone: its caller has the refusal to look at.
It reads shapes in the text: a refusal hidden by any other helper, `assertRaises` with a
class and no words, assertEqual on a kind of "refusal" or "refused", and a refusal joined to a term that is not its reason (a
count, say) are not seen."""
from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOWED: dict[str, str] = {}
REFUSAL_WORDS = ("refusal", "refused", "거절")
PASS_CALLS = ("check", "row", "chk", "ok")
PASS_NAMES = ("ok", "good", "passed", "same")
LOOKS = (".id", ".evidence", ".text", ".reason", ".kind", ".rule")


def src(n) -> str:
    return " ".join(ast.unparse(n).split())


def is_refusal(n) -> bool:
    """One term that says only «refused»: not x.applicable · k == "refusal" · isinstance(x, Refusal) · bool(x.reason)."""
    if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
        return isinstance(n.operand, ast.Attribute) and n.operand.attr == "applicable"
    if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.Eq):
        return isinstance(n.comparators[0], ast.Constant) and n.comparators[0].value in REFUSAL_WORDS
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
        if n.func.id == "isinstance":
            return src(n.args[-1]).split(".")[-1] == "Refusal"
        if n.func.id == "bool" and n.args:
            return is_filler(n.args[0])
    return False


def is_filler(n) -> bool:
    """x.reason standing alone (some words, whichever), or «word not in the reason»: neither names the reason."""
    if isinstance(n, ast.Attribute):
        return n.attr == "reason"
    return isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], ast.NotIn)


def bare(cond) -> bool:
    branches = cond.values if isinstance(cond, ast.BoolOp) and isinstance(cond.op, ast.Or) else [cond]
    for b in branches:
        terms = b.values if isinstance(b, ast.BoolOp) and isinstance(b.op, ast.And) else [b]
        if any(is_refusal(t) for t in terms) and all(is_refusal(t) or is_filler(t) for t in terms):
            return True
    return False


def hands_back(fn) -> set[str]:
    """The names a helper returns: `assert isinstance(b, Refusal); return b` leaves the reason to its caller."""
    return {n.value.id for n in ast.walk(fn) if isinstance(n, ast.Return) and isinstance(n.value, ast.Name)}


def conditions(body):
    """(node, condition) of every pass condition in these statements: check(name, cond), ok(cond, name), ok = cond, assert."""
    for top in body:
        for n in ast.walk(top):
            if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name) and n.targets[0].id in PASS_NAMES:
                yield n, n.value
            elif isinstance(n, ast.Assert):
                yield n, n.test
            elif isinstance(n, ast.Call):
                name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                if name in PASS_CALLS or name == "assertTrue":
                    yield from ((n, a) for a in n.args[:2] if not isinstance(a, (ast.Constant, ast.JoinedStr)))


def of_text(text: str, path: str) -> list[str]:
    tree, out = ast.parse(text), []
    back = {}
    for f in (f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)):
        gives = hands_back(f)
        back.update((id(x), gives) for x in ast.walk(f))
    out += [f"{path}:{n.lineno} bare | {src(c)}" for n, c in conditions([tree]) if bare(c)
            and not (isinstance(c, ast.Call) and c.args and src(c.args[0]) in back.get(id(n), ()))]
    for fn in (f for f in ast.walk(tree) if isinstance(f, ast.FunctionDef)):
        calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr.startswith("assert")]
        whole = src(fn)
        for c in calls:
            a = [src(x) for x in c.args]
            if c.func.attr == "assertIsInstance" and len(a) > 1 and a[1].split(".")[-1] == "Refusal" and not any(w in whole for w in LOOKS) and a[0] not in hands_back(fn):
                out.append(f"{path}:{c.lineno} instance | {src(c)}")
            if c.func.attr == "assertNotEqual" and len(c.args) > 1 and isinstance(c.args[1], ast.Constant) and isinstance(c.args[1].value, str) \
                    and (a[0].endswith((".kind", ".id")) or "'rule'" in a[0]):
                who = a[0].split(".")[0].split("(")[-1] if "getattr(" not in a[0] else a[0].split("getattr(")[1].split(",")[0]
                others = [d for d in calls if d is not c and any(who == getattr(x, "id", None) for x in ast.walk(d))]
                if who == "self" or not others:
                    out.append(f"{path}:{c.lineno} not-this | {src(c)}")
    return sorted(set(out))


def files() -> list[str]:
    got = subprocess.run(["git", "ls-files", "engine", "solver"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return [f for f in got if Path(f).name.startswith("test_") and f.endswith(".py") and Path(f).name != Path(__file__).name]


#: 가드 자신의 시험 — 심은 무른 줄은 전부 잡고, 까닭을 묻는 줄은 하나도 안 잡음
SOFT = ['ok(not giant.applicable, "giant out of domain")', 'check("x", k == "refusal", str(v))', 'ok = not r.applicable',
        'check("x", k == "refusal" or k == "answer" and not v[1])', 'ok = (not far.applicable) or (not far.converged)',
        'check("x", (g.applicable and g.r != b.r) or (not g.applicable and bool(g.reason)))',
        'check("x", k == "refusal" and "C152" not in str(v))',
        'def test_a(self):\n    self.assertIsInstance(f(d), Refusal)', 'def test_a(self):\n    out = f()\n    self.assertNotEqual(out.kind, "root")',
        'def test_a(self):\n    self.assertNotEqual(self.go(1.0).stop.kind, "end")',
        'def test_a(self):\n    out = f()\n    self.assertNotEqual(getattr(out, "evidence", {}).get("rule"), "lid")']
SOUND = ['ok(refused_for(giant, "규산염 맨틀"), "giant")', 'check("x", k == "refusal" and "잔차가 뛴다" in v)', 'ok = not r.applicable and why in r.reason',
         'ok = far is None and _bracket_miss(res)', 'def test_a(self):\n    refused(self, f(d), "input.unknown_key", key="x")',
         'def test_a(self):\n    out = f()\n    self.assertIsInstance(out, Refusal)\n    self.assertEqual(out.id, "a.b")',
         'def test_a(self):\n    out = f()\n    self.assertNotEqual(out.kind, "root")\n    self.assertEqual(out.roots, [])', 'ok = r.applicable and r.x > 1',
         'def refused(d):\n    b = f(d)\n    assert isinstance(b, Refusal)\n    return b']


def main() -> int:
    red = 0
    for want, lines in ((1, SOFT), (0, SOUND)):
        for s in lines:
            good = bool(of_text(s, "planted")) == bool(want)
            red += not good
            print(f"  [{'PASS' if good else 'FAIL'}] {'잡음' if want else '안 잡음'}: {s.splitlines()[-1].strip()[:90]}")
    from refused_for import refused_for
    for reason in ("", "  ", None):
        try:
            refused_for(ValueError("x"), reason)
            red += 1
            print(f"  [FAIL] refused_for 가 까닭 {reason!r} 로 불림")
        except TypeError:
            print(f"  [PASS] refused_for 는 까닭 {reason!r} 로는 안 불림")
    from types import SimpleNamespace as N
    for said, want, out in (("뜻한 까닭", True, N(applicable=False, reason="뜻한 까닭으로 거절")), ("뜻한 까닭", False, N(applicable=False, reason="딴 까닭")),
                            ("뜻한 까닭", False, N(applicable=False, reason=None)), ("뜻한 까닭", False, N(applicable=True, reason="뜻한 까닭")), ("뜻한 까닭", False, None)):
        good = refused_for(out, said) is want
        red += not good
        print(f"  [{'PASS' if good else 'FAIL'}] refused_for({out}) → {want}")
    names = files()
    found = [l for f in names for l in of_text((ROOT / f).read_text(encoding="utf-8"), f) if l.split(" ")[0] not in ALLOWED]
    for l in found:
        print(f"  [FAIL] 까닭을 안 보는 거절 줄 — {l[:220]}")
    ok_n = len(names) > 200
    print(f"  [{'PASS' if ok_n and not found else 'FAIL'}] 시험 파일 {len(names)} 개, 무른 줄 {len(found)}, 허용 목록 {len(ALLOWED)}")
    return int(bool(red or found or not ok_n))


if __name__ == "__main__":
    sys.exit(main())
