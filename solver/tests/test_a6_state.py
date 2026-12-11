# A6 상태 가드 — solver/ 에 고칠 수 있는 모듈 수준 객체와 global 이 없는지 AST 로 훑는다 (phase1-design §T A6 첫째)
"""phase1-design.frozen.md §T, A6 guard 1: an AST scan of `solver/` finds no mutable module-level assignment and no
`global`; a planted one fails. §A6: «There are no mutable module-level objects, no `global`, no id()-keyed side
tables (A10)». The scan reads every `solver/**/*.py` except the tests and dot-directories (the venv).

Run from the worktree root:  solver/.venv/bin/python -m unittest solver.tests.test_a6_state
"""
import ast
import dataclasses
import importlib
import pathlib
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

#: Calls that build a mutable container.
MUTABLE_CALLS = {"list", "dict", "set", "bytearray", "defaultdict", "OrderedDict", "Counter", "deque", "ChainMap",
                 "sorted"}

#: Decorators that keep a memo on the function object (r2).
MEMO_DECORATORS = {"lru_cache", "cache", "cached_property"}

#: Findings that are known and owned, each removed by its owner's commit. An entry that no longer fires fails the
#: test (stale), so the list only shrinks. (file, line text start) → owner and reason.
KNOWN = {
    ("legacy_materials.py", "_PRISTINE"): "b9: §A6 adapter debt, the process_state snapshot taken at import",
    ("legacy_materials.py", "_NOT_AT_REST"): "b9: §A6 adapter debt, the import-time at-rest check",
}


def _mutable(v) -> bool:
    if isinstance(v, (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)):
        return True
    if isinstance(v, ast.Call):
        f = v.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        return name in MUTABLE_CALLS
    return False


#: Module-level ContextVars that are reviewed against §A6 as call-scoped channels (r2 rule 3 on R-mid 7bb3717e): each
#: `.set()` keeps its token and is reset in a `finally` of the same function, so no state outlives the call. Any
#: other module-level ContextVar is a finding. (file, name) → reason.
CONTEXTVARS = {
    ("solve.py", "_RESOLVED"): "R-mid (68 H1): solve() sets a fresh list for its one call and resets it in finally; "
                               "_solve's recompute appends the x₀-set body between the two",
}


#: Owner «가» (12-13, alloy landing): module-level sets that only an audit hook fills. They record what the process
#: opened, never what it computes, so they cannot carry a result from one call into another. Each must be mutated
#: only inside a function its own module passes to sys.addaudithook (checked below, planted). (file, name) → reason.
AUDIT_SINKS = {
    ("run_oracle.py", "_ENGINE_OPENS"): "closure split no-escape hook: engine/ opens, read only at header time",
}


def audit_sink_misuse(src: str, name: str) -> list:
    """Lines where `name` is mutated or rebound outside a function passed to sys.addaudithook in this source."""
    tree = ast.parse(src)
    hooks = {a.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "addaudithook" for a in n.args if isinstance(a, ast.Name)}
    inside = set()
    for f in tree.body:
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name in hooks:
            inside |= {id(n) for n in ast.walk(f)}
    bad, top = [], 0
    for n in ast.walk(tree):
        hit = (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
               and n.func.value.id == name and n.func.attr not in ("copy", "__contains__"))
        hit |= isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign)) and any(
            isinstance(t, ast.Name) and t.id == name for t in (n.targets if isinstance(n, ast.Assign) else [n.target]))
        hit |= isinstance(n, ast.Global) and name in n.names
        if hit and id(n) not in inside:
            if isinstance(n, (ast.Assign, ast.AnnAssign)) and n in tree.body and top == 0:
                top = 1                                                      # the one module-level binding
                continue
            bad.append(n.lineno)
    return bad


def _contextvar(v) -> bool:
    if isinstance(v, ast.Call):
        f = v.func
        return (f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None) == "ContextVar"
    return False


def _target_name(t) -> str:
    return t.id if isinstance(t, ast.Name) else ast.unparse(t)


LOCAL_RESULT = "module-level binding of a local function's result"


def _local_factory_call(v, local_defs) -> bool:
    """A call to a function defined in the same module: its result (e.g. a closure over a memo) can carry state."""
    return isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id in local_defs


def findings(source: str, name: str) -> list:
    """(file, target, line, what) for each module-level mutable assignment, module-level binding of a same-module
    function's result (r2), module-level augmented assignment, `global` statement, mutable default argument, memo
    decorator and mutable class attribute anywhere in `source` (the last three r2, on 0244a471)."""
    tree = ast.parse(source)
    out = []
    local_defs = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    for n in tree.body:
        value = getattr(n, "value", None)
        if isinstance(n, (ast.Assign, ast.AnnAssign)) and value is not None and _local_factory_call(value, local_defs):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]
            out += [(name, _target_name(t), n.lineno, LOCAL_RESULT) for t in targets]
        elif isinstance(n, ast.Assign) and _mutable(n.value):
            out += [(name, _target_name(t), n.lineno, "mutable module-level assignment") for t in n.targets]
        elif isinstance(n, ast.AnnAssign) and n.value is not None and _mutable(n.value):
            out.append((name, _target_name(n.target), n.lineno, "mutable module-level assignment"))
        elif isinstance(n, ast.AugAssign):
            out.append((name, _target_name(n.target), n.lineno, "module-level augmented assignment"))
        elif isinstance(n, (ast.Assign, ast.AnnAssign)) and value is not None and _contextvar(value):
            targets = n.targets if isinstance(n, ast.Assign) else [n.target]   # r2: state that a set() never resets
            out += [(name, _target_name(t), n.lineno, "module-level ContextVar") for t in targets]
    for n in ast.walk(tree):
        if isinstance(n, ast.Global):
            out += [(name, g, n.lineno, "global statement") for g in n.names]
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):       # r2: defaults persist per def
            label = getattr(n, "name", "<lambda>")
            for d in list(n.args.defaults) + [d for d in n.args.kw_defaults if d is not None]:
                if _mutable(d):
                    out.append((name, label, n.lineno, "mutable default argument"))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):                   # r2: a memo on the function
            for dec in n.decorator_list:
                f = dec.func if isinstance(dec, ast.Call) else dec
                dn = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
                if dn in MEMO_DECORATORS:
                    out.append((name, n.name, n.lineno, "memo decorator"))
        if isinstance(n, ast.ClassDef):                                              # r2: class attributes persist
            for c in n.body:
                v = getattr(c, "value", None)
                if isinstance(c, (ast.Assign, ast.AnnAssign)) and v is not None and _mutable(v):
                    tg = c.targets[0] if isinstance(c, ast.Assign) else c.target
                    out.append((name, f"{n.name}.{_target_name(tg)}", c.lineno, "mutable class attribute"))
    return out


_ATOMS = (str, bytes, int, float, complex, bool, type(None), type, types.BuiltinFunctionType)


def deep_frozen(x, _seen=None) -> bool:
    """True if `x` cannot change: atoms, and tuples, frozensets, read-only mappings, frozen dataclasses and functions
    whose contents (closure cells, defaults) are themselves deep-frozen."""
    _seen = set() if _seen is None else _seen
    if id(x) in _seen:
        return True
    _seen.add(id(x))
    if isinstance(x, _ATOMS):
        return True
    if isinstance(x, (tuple, frozenset)):
        return all(deep_frozen(v, _seen) for v in x)
    if isinstance(x, types.MappingProxyType):
        return all(deep_frozen(k, _seen) and deep_frozen(v, _seen) for k, v in x.items())
    if dataclasses.is_dataclass(x) and not isinstance(x, type):
        return x.__dataclass_params__.frozen and all(deep_frozen(getattr(x, f.name), _seen)
                                                     for f in dataclasses.fields(x))
    if isinstance(x, types.FunctionType):
        cells = [c.cell_contents for c in (x.__closure__ or ())]
        return all(deep_frozen(v, _seen) for v in cells + list(x.__defaults__ or ()))
    if hasattr(x, "pattern") and hasattr(x, "flags"):               # a compiled regex
        return True
    return False


def scan() -> list:
    """The static findings, with a same-module function's result checked at run time: kept only if the bound value
    is not deep-frozen (e.g. ROLES and REGISTRY are read-only mappings of frozen entries)."""
    out = []
    for p in sorted(ROOT.rglob("*.py")):
        parts = p.relative_to(ROOT).parts
        if "tests" in parts or any(x.startswith(".") for x in parts):     # the tests, and the venv
            continue
        rel = str(p.relative_to(ROOT))
        for f in findings(p.read_text(encoding="utf-8"), rel):
            if f[3] == LOCAL_RESULT:
                mod = importlib.import_module("solver." + rel[:-3].replace("/", "."))
                if deep_frozen(getattr(mod, f[1])):
                    continue
            out.append(f)
    return out


class NoModuleState(unittest.TestCase):
    def test_solver_has_no_unowned_module_state(self):
        got = scan()
        new = [f for f in got if (f[0], f[1]) not in KNOWN and (f[0], f[1]) not in CONTEXTVARS
               and (f[0], f[1]) not in AUDIT_SINKS]
        self.assertEqual(new, [], "mutable module state or global in solver/ (phase1-design §A6)")

    def test_known_entries_still_fire(self):
        """An owned entry that was fixed must leave KNOWN in the same commit (the list only shrinks)."""
        fired = {(f[0], f[1]) for f in scan()}
        self.assertEqual(sorted(k for k in KNOWN if k not in fired), [])

    def test_reviewed_contextvars_fire_and_are_reset_in_finally(self):
        """Each reviewed ContextVar is still found, and every `<name>.set(...)` in its file binds a token that a
        `<name>.reset(token)` in a `finally` of the same function releases (r2 rule 3 on R-mid 7bb3717e)."""
        fired = {(f[0], f[1]) for f in scan() if f[3] == "module-level ContextVar"}
        self.assertEqual(sorted(k for k in CONTEXTVARS if k not in fired), [])
        for rel, var in CONTEXTVARS:
            tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
            sets = 0
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                for st in ast.walk(fn):
                    if isinstance(st, ast.Call) and isinstance(st.func, ast.Attribute) and st.func.attr == "set" \
                            and isinstance(st.func.value, ast.Name) and st.func.value.id == var:
                        sets += 1
                        tok = next((a.targets[0].id for a in ast.walk(fn) if isinstance(a, ast.Assign)
                                    and a.value is st and isinstance(a.targets[0], ast.Name)), None)
                        self.assertIsNotNone(tok, f"{rel}: {var}.set() in {fn.name} keeps no token")
                        resets = [c for t in ast.walk(fn) if isinstance(t, ast.Try) for b in t.finalbody
                                  for c in ast.walk(b) if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                                  and c.func.attr == "reset" and isinstance(c.func.value, ast.Name)
                                  and c.func.value.id == var and any(isinstance(x, ast.Name) and x.id == tok
                                                                     for x in c.args)]
                        self.assertTrue(resets, f"{rel}: {var}.set() in {fn.name} is not reset in a finally")
            self.assertGreater(sets, 0, f"{rel}: {var} is never set")

    def test_audit_sinks_fire_and_are_filled_only_by_their_hook(self):
        fired = {(f[0], f[1]) for f in scan()}
        for (fn, name) in AUDIT_SINKS:
            with self.subTest(sink=name):
                self.assertIn((fn, name), fired)                             # still a finding, so still listed
                self.assertEqual(audit_sink_misuse((ROOT / fn).read_text(encoding="utf-8"), name), [])

    def test_the_scan_reads_files(self):
        self.assertGreater(len(list(ROOT.glob("*.py"))), 10)                 # control: it is looking at solver/


class PlantedControls(unittest.TestCase):
    def test_audit_sink_plants(self):
        hook = "import sys\n_S = set()\ndef _h(e, a):\n    _S.add(e)\nsys.addaudithook(_h)\n"
        self.assertEqual(audit_sink_misuse(hook, "_S"), [])                  # benign: the hook alone fills it
        for extra in ("def f():\n    _S.add(1)\n", "_S.update({1})\n", "def f():\n    global _S\n    _S = set()\n",
                      "_S = set()\n", "def g(e, a):\n    _S.discard(e)\n"):
            with self.subTest(extra=extra):
                self.assertNotEqual(audit_sink_misuse(hook + extra, "_S"), [])


    def test_each_planted_form_fails(self):
        for src, what in (("_X = {}", "mutable module-level assignment"),
                          ("_X: list = []", "mutable module-level assignment"),
                          ("_X = dict(a=1)", "mutable module-level assignment"),
                          ("_X = sorted(y)", "mutable module-level assignment"),
                          ("_X = collections.defaultdict(int)", "mutable module-level assignment"),
                          ("Loader.table = {k: 1 for k in 'ab'}", "mutable module-level assignment"),
                          ("_N = 0\n_N += 1", "module-level augmented assignment"),
                          ("def f():\n    global _N\n    _N = 1", "global statement"),
                          ("@functools.lru_cache(maxsize=None)\ndef f(x):\n    return x", "memo decorator"),
                          ("@cache\ndef f(x):\n    return x", "memo decorator"),
                          ("class C:\n    @cached_property\n    def p(self):\n        return 1", "memo decorator"),
                          ("def f(x, _m={}):\n    return x", "mutable default argument"),
                          ("class C:\n    def m(self, *, acc=[]):\n        return acc", "mutable default argument"),
                          ("g = lambda x, s=set(): x", "mutable default argument"),
                          ("class C:\n    table = {}", "mutable class attribute"),
                          ("class C:\n    seen: list = []", "mutable class attribute"),
                          ("def _make():\n    memo = {}\n    return lambda k: memo.setdefault(k, k)\nget = _make()",
                           "module-level binding of a local function's result"),
                          ("_V = contextvars.ContextVar('v', default=None)", "module-level ContextVar"),
                          ("_V: ContextVar = ContextVar('v')", "module-level ContextVar")):
            with self.subTest(src=src):
                self.assertIn(what, [f[3] for f in findings(src, "planted.py")])

    def test_deep_frozen(self):
        def make():
            memo = {}
            return lambda k: memo.setdefault(k, k)
        self.assertFalse(deep_frozen(make()))                              # planted: a closure over a memo
        self.assertFalse(deep_frozen(types.MappingProxyType({"a": [1]})))  # planted: a list inside a proxy
        self.assertTrue(deep_frozen(types.MappingProxyType({"a": (1, "x")})))
        from solver import body as bd, refusals
        self.assertTrue(deep_frozen(bd.ROLES))
        self.assertTrue(deep_frozen(refusals.REGISTRY))

    def test_immutable_forms_pass(self):
        for src in ("_X = (1, 2)", "_X = frozenset({1})", "_X = types.MappingProxyType({'a': 1})", "_X = 'a'",
                    "def f(x, k=(1, 2), *, n=None):\n    return x",
                    "@dataclasses.dataclass\nclass C:\n    xs: list = dataclasses.field(default_factory=list)",
                    "class C:\n    NAMES = ('a', 'b')",
                    "def f():\n    x = {}\n    x['a'] = 1", "class C:\n    pass"):
            with self.subTest(src=src):
                self.assertEqual(findings(src, "planted.py"), [])


if __name__ == "__main__":
    unittest.main()
