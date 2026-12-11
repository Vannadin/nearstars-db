# OUTPUT_ONLY 모듈(기록 전용, 닫힘 밖)과 그 수입자를 AST 로 지키는 가드 g1–g6 과 심은 변이들 (closure-split 설계 ac5e2e68 §2, 동결 뒤 노트 1·2)
"""The gate guard of the closure split (design ac5e2e68 §2; post-freeze note 1: g4's «into» sentence, g2's two own-value
fields; post-freeze note 2: `_one`'s try/finally form).

A module in solver.fall_sets.OUTPUT_ONLY is left out of every hashed closure by name. That is safe only while it cannot
change a value or a state a value reads, and while its callers neither use what it gives back nor hand it an object.
These checks read the code (AST), not names:
  g1  the module is a leaf: module-level imports of os, sys, time only; module-level names are int/str/bytes constants;
  g2  its function bodies use an allow-list of nodes and calls; a str parameter enters text only as an element of
      "".join([...]); the one float parameter only as an f-string field with spec .1f; the only other f-string fields
      are exactly os.getpid() and time.strftime(<str literal>);
  g3  no try, except or raise (falls under g2's allow-list; named apart);
  g4  every importer in a closure listing references the module only as `import <m>` and as whole-statement calls
      `<m>.f(args)` with args repr(x), a literal, or time.time() - <name> bound by <name> = time.time() in the same
      function; no from-import, no assignment from or into it, no passing it or its attributes as a value; a try may
      enclose such a call only in parallel_points' two named forms;
  g5  every member of OUTPUT_ONLY passes g1-g3;
  g6  any other tracked file holding a marker value, a marker name or an import of the module is a gate step whose
      declared globs reach engine/point_lines.py.
Each check has planted sources that must turn it red.
"""
import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from solver import fall_sets as fs  # noqa: E402

MOD_IMPORTS = {"os", "sys", "time"}
#: calls allowed inside an OUTPUT_ONLY module, as dotted names (g2); "".join, .encode and .decode are checked apart
CALLS = {"len", "os.getpid", "time.strftime", "sys.stdout.write", "sys.stdout.flush", "sys.stdout.reconfigure"}
NODES = (ast.FunctionDef, ast.arguments, ast.arg, ast.Expr, ast.Assign, ast.Name, ast.Constant, ast.Call, ast.Attribute,
         ast.List, ast.JoinedStr, ast.FormattedValue, ast.If, ast.Compare, ast.Gt, ast.GtE, ast.Lt, ast.LtE, ast.Eq,
         ast.NotEq, ast.BinOp, ast.Sub, ast.Add, ast.Subscript, ast.Slice, ast.keyword, ast.Load, ast.Store)


def dotted(n):
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
        return ".".join(reversed(parts))
    return None


def is_join(call):
    """"".join([...]): the one way a str parameter enters a line (str.join copies characters, no method of the item runs)."""
    f = call.func
    return (isinstance(f, ast.Attribute) and f.attr == "join" and isinstance(f.value, ast.Constant)
            and f.value.value == "" and len(call.args) == 1 and not call.keywords and isinstance(call.args[0], ast.List))


def check_leaf(src, name="module"):
    """g1, g2, g3 on one OUTPUT_ONLY module's source → [problems]."""
    out = []
    tree = ast.parse(src)
    own = {st.name for st in tree.body if isinstance(st, ast.FunctionDef)}   # pfn-2: calls between its own functions
    out += check_own_calls(tree, own, name)
    for i, st in enumerate(tree.body):
        if isinstance(st, ast.Import):
            bad = [a.name for a in st.names if a.name not in MOD_IMPORTS or a.asname]
            out += [f"g1 {name}: import {b}" for b in bad]
        elif isinstance(st, ast.ImportFrom):
            out.append(f"g1 {name}: from {st.module} import …")
        elif isinstance(st, ast.Assign):
            if not (len(st.targets) == 1 and isinstance(st.targets[0], ast.Name) and isinstance(st.value, ast.Constant)
                    and type(st.value.value) in (int, str, bytes)):
                out.append(f"g1 {name}: module-level name not an int/str/bytes constant (line {st.lineno})")
        elif isinstance(st, ast.Expr) and i == 0 and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str):
            pass                                                      # the docstring
        elif isinstance(st, ast.FunctionDef):
            out += check_function(st, name, own)
        else:
            out.append(f"g1 {name}: module-level {type(st).__name__} (line {st.lineno})")
    return out


def check_own_calls(tree, own, name):
    """pfn-2 item 4 (68 H1-H2, r2 H2): a call to one of the module's own functions resolves to its module-level def only
    when the calling function binds that name nowhere (parameter or assignment; g2 has no for, with or import inside a
    function); and the call graph among them is acyclic (a cycle would add RecursionError, outside g3's list)."""
    out, edges = [], {}
    for fn in (st for st in tree.body if isinstance(st, ast.FunctionDef)):
        bound = {a.arg for a in fn.args.args + fn.args.kwonlyargs + fn.args.posonlyargs}
        bound |= {t.id for n in ast.walk(fn) if isinstance(n, (ast.Assign, ast.AugAssign, ast.AnnAssign))
                  for t in (n.targets if isinstance(n, ast.Assign) else [n.target]) if isinstance(t, ast.Name)}
        calls = {n.func.id for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                 and n.func.id in own}
        for c in sorted(calls & bound):
            out.append(f"g2 {name}.{fn.name}: own-function name {c} is bound in the caller (shadowed)")
        edges[fn.name] = calls - bound
    state = {}

    def visit(f, path):
        if state.get(f) == 1:
            out.append(f"g2 {name}: own-function call cycle {' -> '.join(path + [f])}")
            return
        if state.get(f) == 2:
            return
        state[f] = 1
        for g in sorted(edges.get(f, ())):
            visit(g, path + [f])
        state[f] = 2
    for f in sorted(edges):
        visit(f, [])
    return out


def check_function(fn, name, own=frozenset()):
    out = []
    where = f"{name}.{fn.name}"
    if fn.decorator_list or fn.returns or fn.args.defaults or fn.args.kw_defaults or fn.args.vararg or fn.args.kwarg \
            or fn.args.kwonlyargs or fn.args.posonlyargs:
        out.append(f"g2 {where}: decorators, defaults, annotations or star arguments")
    params = [a.arg for a in fn.args.args]
    if any(a.annotation for a in fn.args.args):
        out.append(f"g2 {where}: annotated parameter")
    float_param = "seconds" if "seconds" in params else None
    str_params = set(params) - {float_param}
    body = fn.body[1:] if (fn.body and isinstance(fn.body[0], ast.Expr) and isinstance(fn.body[0].value, ast.Constant)
                           and isinstance(fn.body[0].value.value, str)) else fn.body
    for st in body:
        for n in ast.walk(st):
            if isinstance(n, (ast.Try, ast.Raise, ast.ExceptHandler)) or type(n).__name__ == "TryStar":
                out.append(f"g3 {where}: {type(n).__name__} (line {n.lineno})")
            elif not isinstance(n, NODES):
                out.append(f"g2 {where}: node {type(n).__name__} (line {getattr(n, 'lineno', '?')})")
        out += check_statement(st, where, str_params, float_param, own)
    return out


def check_statement(st, where, str_params, float_param, own=frozenset()):
    out = []
    parents = {}
    for p in ast.walk(st):
        for c in ast.iter_child_nodes(p):
            parents[c] = p
    for n in ast.walk(st):
        if isinstance(n, ast.Assign):
            if not all(isinstance(t, ast.Name) for t in n.targets):
                out.append(f"g2 {where}: assignment to a non-local target (line {n.lineno})")
            if any(isinstance(t, ast.Name) and t.id in str_params | {float_param} for t in n.targets):
                out.append(f"g2 {where}: assignment to a parameter (line {n.lineno})")
        elif isinstance(n, ast.Call):
            d = dotted(n.func)
            if is_join(n):
                continue
            if isinstance(n.func, ast.Attribute) and n.func.attr in ("encode", "decode"):
                recv = n.func.value
                if isinstance(recv, ast.Name) and recv.id in str_params | {float_param}:
                    out.append(f"g2 {where}: .{n.func.attr} on a parameter (line {n.lineno})")
                continue
            if d == "len":
                if any(isinstance(a, ast.Name) and a.id in str_params | {float_param} for a in n.args):
                    out.append(f"g2 {where}: len on a parameter (line {n.lineno})")
                continue
            if d == "time.strftime":
                if not (len(n.args) == 1 and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                    out.append(f"g2 {where}: time.strftime without one str literal (line {n.lineno})")
                continue
            if d in own:                                          # held to the same rules (pfn-2); args checked as names
                continue
            if d not in CALLS:
                out.append(f"g2 {where}: call {d or ast.dump(n.func)[:40]} (line {n.lineno})")
        elif isinstance(n, ast.FormattedValue):
            if n.conversion != -1:
                out.append(f"g2 {where}: f-string conversion (line {n.lineno})")
            v = n.value
            spec = "".join(c.value for c in n.format_spec.values if isinstance(c, ast.Constant)) if n.format_spec else ""
            ok = (isinstance(v, ast.Name) and v.id == float_param and spec == ".1f") or \
                 (isinstance(v, ast.Call) and dotted(v.func) == "os.getpid" and not v.args and not spec) or \
                 (isinstance(v, ast.Call) and dotted(v.func) == "time.strftime" and len(v.args) == 1
                  and isinstance(v.args[0], ast.Constant) and isinstance(v.args[0].value, str) and not spec)
            if not ok:
                out.append(f"g2 {where}: f-string field {ast.unparse(v)}{':' + spec if spec else ''} (line {n.lineno})")
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id in str_params:
            par = parents.get(n)
            gp = parents.get(par)
            if not (isinstance(par, ast.List) and isinstance(gp, ast.Call) and is_join(gp)):
                out.append(f"g2 {where}: str parameter {n.id} used outside \"\".join([...]) (line {n.lineno})")
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id == float_param:
            if not isinstance(parents.get(n), ast.FormattedValue):
                out.append(f"g2 {where}: float parameter used outside its f-string field (line {n.lineno})")
        elif isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            if any(isinstance(s, ast.Name) and s.id in str_params for s in (n.left, n.right)):
                out.append(f"g2 {where}: + on a parameter (line {n.lineno})")
    return out


# ── g4: importers ────────────────────────────────────────────────────────────────────────────────────────────────────
def _time_bound(fn):
    """Names bound by `<name> = time.time()` in a function."""
    return {t.id for n in ast.walk(fn) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call)
            and dotted(n.value.func) == "time.time" and not n.value.args for t in n.targets if isinstance(t, ast.Name)}


def _arg_ok(a, bound):
    if isinstance(a, ast.Call) and dotted(a.func) == "repr" and len(a.args) == 1 and not a.keywords:
        return True
    if isinstance(a, ast.Constant) and type(a.value) in (str, int, float):
        return True
    return (isinstance(a, ast.BinOp) and isinstance(a.op, ast.Sub) and isinstance(a.left, ast.Call)
            and dotted(a.left.func) == "time.time" and not a.left.args and isinstance(a.right, ast.Name)
            and a.right.id in bound)


def _form_line_buffered(tr, mod):
    """parallel_points._line_buffered (design ac5e2e68 g4): try: <mod>.line_buffered() / except (AttributeError,
    ValueError): pass — nothing else in either body."""
    if tr.orelse or tr.finalbody or len(tr.body) != 1 or len(tr.handlers) != 1:
        return False
    h = tr.handlers[0]
    call = tr.body[0]
    return (isinstance(call, ast.Expr) and isinstance(call.value, ast.Call) and dotted(call.value.func) ==
            f"{mod}.line_buffered" and not call.value.args and not call.value.keywords and h.name is None
            and isinstance(h.type, ast.Tuple) and [dotted(e) for e in h.type.elts] == ["AttributeError", "ValueError"]
            and len(h.body) == 1 and isinstance(h.body[0], ast.Pass))


def _form_one(tr, mod):
    """parallel_points._one (post-freeze note 2): try: return _FN(*job) / finally: <mod>.ended(...) — no except, no
    else, one statement in each body."""
    if tr.handlers or tr.orelse or len(tr.body) != 1 or len(tr.finalbody) != 1:
        return False
    r, e = tr.body[0], tr.finalbody[0]
    return (isinstance(r, ast.Return) and isinstance(r.value, ast.Call) and dotted(r.value.func) == "_FN"
            and len(r.value.args) == 1 and isinstance(r.value.args[0], ast.Starred)
            and isinstance(r.value.args[0].value, ast.Name) and r.value.args[0].value.id == "job"
            and not r.value.keywords and isinstance(e, ast.Expr) and isinstance(e.value, ast.Call)
            and dotted(e.value.func) == f"{mod}.ended")


#: the only try statements that may enclose a call into an OUTPUT_ONLY module: (file, function, form)
TRY_FORMS = {("engine/parallel_points.py", "_line_buffered"): _form_line_buffered,
             ("engine/parallel_points.py", "_one"): _form_one}


def check_importer(src, rel, mods=None):
    """g4 on one importer's source → [problems]."""
    mods = set(mods or fs.OUTPUT_ONLY)
    out = []
    tree = ast.parse(src)
    parents = {}
    for p in ast.walk(tree):
        for c in ast.iter_child_nodes(p):
            parents[c] = p
    ok_calls = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            m = (n.module or "").split(".")[-1]
            if m in mods or any(a.name in mods for a in n.names):
                out.append(f"g4 {rel}: from-import of an OUTPUT_ONLY module (line {n.lineno})")
        elif isinstance(n, ast.Import):
            for a in n.names:
                if a.name in mods and a.asname:
                    out.append(f"g4 {rel}: import {a.name} as {a.asname} (line {n.lineno})")
        elif isinstance(n, ast.Expr) and isinstance(n.value, ast.Call) and isinstance(n.value.func, ast.Attribute) \
                and isinstance(n.value.func.value, ast.Name) and n.value.func.value.id in mods:
            fn = n
            while fn is not None and not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fn = parents.get(fn)
            bound = _time_bound(fn) if fn is not None else set()
            call = n.value
            if call.keywords or not all(_arg_ok(a, bound) for a in call.args):
                out.append(f"g4 {rel}: {ast.unparse(call)} passes something other than repr(...), a literal or "
                           f"time.time() - <name> (line {n.lineno})")
            ok_calls.add(call.func.value)
            # an enclosing try
            p = parents.get(n)
            while p is not None and not isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Module)):
                if isinstance(p, (ast.With, ast.AsyncWith)):
                    # pfn-2 (r2 H1 b, directing: a tightening): any context manager may swallow (__exit__ returning
                    # true), and its class is not known from the AST, so every with is red: fail closed
                    out.append(f"g4 {rel}: a with encloses {ast.unparse(call)} (line {p.lineno})")
                elif isinstance(p, ast.Try) or type(p).__name__ == "TryStar":
                    form = TRY_FORMS.get((rel, fn.name if fn is not None else None))
                    if not (isinstance(p, ast.Try) and form and form(p, call.func.value.id)):
                        out.append(f"g4 {rel}: a try encloses {ast.unparse(call)} outside its named form "
                                   f"(line {p.lineno})")
                p = parents.get(p)
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id in mods and n not in ok_calls:
            out.append(f"g4 {rel}: {n.id} used as a value, assigned or assigned into (line {n.lineno})")
        elif isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id in mods \
                and n.value not in ok_calls:
            pass                                                      # reported through its Name above
    return out


def closure_importers():
    """Every tracked .py in any closure listing (fs.closure, fs.engine_static, every files.yaml entry's code closure)
    that mentions an OUTPUT_ONLY module by name."""
    from derived import check as ck
    files = {f"solver/{m}.py" for m in fs.closure()} | set(fs.engine_static()["modules"])
    for name, e in ck.entries(ck.load_list()).items():
        if e.get("code"):
            files |= set(ck.closure(e["code"]))
    pat = re.compile(r"\b(" + "|".join(sorted(fs.OUTPUT_ONLY)) + r")\b")
    return sorted(f for f in files if f.endswith(".py") and (REPO / f).is_file()
                  and pat.search((REPO / f).read_text(encoding="utf-8")))


# ── g6: other readers ────────────────────────────────────────────────────────────────────────────────────────────────
def marker_holders(mods=None):
    """Tracked files outside the OUTPUT_ONLY modules holding a marker value, a marker name or an import of one."""
    mods = sorted(mods or fs.OUTPUT_ONLY)
    vals, names = [], ["START_MARK", "END_MARK"]
    for m in mods:
        t = ast.parse((REPO / "engine" / f"{m}.py").read_text(encoding="utf-8"))
        for st in t.body:
            if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name) and st.targets[0].id in names:
                vals.append(st.value.value)
    imp = re.compile(r"^\s*(import|from)\s+[\w.]*\b(" + "|".join(mods) + r")\b", re.M)
    own = {f"engine/{m}.py" for m in mods}
    ls = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z"], capture_output=True, check=True).stdout
    out = {}
    for rel in ls.decode().split("\0"):
        if not rel or rel in own:
            continue
        p = REPO / rel
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        hit = [v for v in vals if v in text] + [n for n in names if n in text] + (["import"] if imp.search(text) else [])
        if hit:
            out[rel] = hit
    return out


def reaching_steps(rel):
    """Gate steps (check.sh) whose command names `rel`, with whether their declared globs reach engine/point_lines.py."""
    import gate_step_inputs as gsi
    decl = gsi.load()
    steps = {}
    base = Path(rel).name
    for line in (REPO / "scripts" / "check.sh").read_text(encoding="utf-8").splitlines():
        m = re.match(r'\s*step "([^"]+)" (.*)', line)
        if m and (rel in m.group(2) or (base in m.group(2) and rel.startswith("engine/") and "cd engine" in m.group(2))):
            steps[m.group(1)] = any(gsi.matches(f"engine/{x}.py", (decl.get(m.group(1)) or {}).get("globs") or [])
                                    for x in fs.OUTPUT_ONLY)
    return steps


def check_readers(holders, importers):
    out = []
    for rel, hit in sorted(holders.items()):
        if rel in importers or rel == "solver/tests/test_output_only.py" and False:
            continue
        st = reaching_steps(rel)
        if not any(st.values()):
            out.append(f"g6 {rel} holds {hit} but no gate step running it declares engine/point_lines.py ({st or 'no step'})")
    return out


# ── the tests ────────────────────────────────────────────────────────────────────────────────────────────────────────
def _src(m):
    return (REPO / "engine" / f"{m}.py").read_text(encoding="utf-8")


PP = "engine/parallel_points.py"


class TestOutputOnly(unittest.TestCase):

    def test_g1_g3_g5_every_member_is_a_leaf(self):
        self.assertEqual(sorted(fs.OUTPUT_ONLY), ["point_lines"])
        for m in sorted(fs.OUTPUT_ONLY):
            self.assertEqual(check_leaf(_src(m), m), [], m)

    def test_g4_every_closure_importer(self):
        imp = closure_importers()
        self.assertIn(PP, imp)                                    # the one importer today
        for rel in imp:
            if rel.startswith("solver/fall_sets") or rel.startswith("derived/"):
                continue                                          # name the list (OUTPUT_ONLY), never import it
            self.assertEqual(check_importer((REPO / rel).read_text(encoding="utf-8"), rel), [], rel)

    def test_g6_other_readers_are_gate_steps_reaching_the_module(self):
        imp = set(closure_importers())
        holders = marker_holders()
        self.assertIn("engine/test_esf6_pool.py", holders)
        self.assertEqual(check_readers(holders, imp), [])


def _leaf_red(test, src, want):
    got = check_leaf(src, "plant")
    test.assertTrue(any(want in g for g in got), f"plant not red for {want!r}: {got}")


def _imp_red(test, src, want, rel=PP):
    got = check_importer(src, rel)
    test.assertTrue(any(want in g for g in got), f"plant not red for {want!r}: {got}")


class TestPlants(unittest.TestCase):
    """Each plant is red; the identity copies are green."""

    def setUp(self):
        self.pl = _src("point_lines")
        self.pp = (REPO / PP).read_text(encoding="utf-8")

    def _sub(self, src, a, b):
        self.assertEqual(src.count(a), 1, a)
        return src.replace(a, b)

    def test_identity_controls(self):
        self.assertEqual(check_leaf(self.pl, "plant"), [])
        self.assertEqual(check_importer(self.pp, PP), [])

    # g1
    def test_leaf_imports_process_state(self):
        _leaf_red(self, self._sub(self.pl, "import time\n", "import time\nimport process_state\n"), "g1")

    def test_leaf_module_level_call(self):
        _leaf_red(self, self.pl + "\nX = len('a')\n", "g1")

    # g2
    def test_returns_a_value(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n", "    sys.stdout.flush()\n    return 1\n"), "g2")

    def test_calls_open(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n", "    sys.stdout.flush()\n    open('x')\n"), "g2")

    def test_writes_sys_modules(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n",
                                  "    sys.stdout.flush()\n    sys.modules['interior'].X = 1\n"), "g2")

    def test_sets_environ(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n",
                                  "    sys.stdout.flush()\n    os.environ['NS_X'] = '1'\n"), "g2")

    def test_calls_sys_exit(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n", "    sys.stdout.flush()\n    sys.exit(0)\n"), "g2")

    def test_label_repr_conversion(self):
        _leaf_red(self, self._sub(self.pl, 'f" · {seconds:.1f} s"', 'f" · {label!r} {seconds:.1f} s"'), "g2")

    def test_label_in_fstring_field(self):
        _leaf_red(self, self._sub(self.pl, 'f" · {seconds:.1f} s"', 'f" · {label} {seconds:.1f} s"'), "g2")

    def test_label_joined_with_plus(self):
        _leaf_red(self, self._sub(self.pl, 'say("".join([END_MARK, SEP, label, f" · {seconds:.1f} s"]))',
                                  'say(END_MARK + label)'), "g2")

    def test_getpid_arithmetic_field(self):
        _leaf_red(self, self._sub(self.pl, "{os.getpid()}", "{os.getpid() + 1}"), "g2")

    def test_strftime_non_literal(self):
        _leaf_red(self, self._sub(self.pl, "{time.strftime('%H:%M:%S')}", "{time.strftime(label)}"), "g2")

    def test_len_on_parameter(self):
        _leaf_red(self, self._sub(self.pl, '    text = "".join([line, NEWLINE])\n',
                                  '    text = "".join([line, NEWLINE])\n    n = len(line)\n'), "g2")

    def test_global(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n", "    global X\n    sys.stdout.flush()\n"), "g2")

    # g3
    def test_try_in_leaf(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n",
                                  "    try:\n        sys.stdout.flush()\n    except OSError:\n        pass\n"), "g3")

    def test_raise_in_leaf(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n",
                                  "    sys.stdout.flush()\n    raise ValueError\n"), "g3")

    # g4
    def test_uses_the_result(self):
        _imp_red(self, self._sub(self.pp, "    point_lines.started(repr(job[0]))\n",
                                 "    x = point_lines.started(repr(job[0]))\n"), "g4")

    def test_from_import(self):
        _imp_red(self, self._sub(self.pp, "import point_lines\n", "import point_lines\nfrom point_lines import say\n"),
                 "g4")

    def test_assign_into(self):                                   # r2 n1 on pfn-1: the «into» half
        _imp_red(self, self._sub(self.pp, "_FN = None\n", "_FN = None\npoint_lines.X = 1\n"), "g4")

    def test_passes_job_itself(self):
        _imp_red(self, self._sub(self.pp, "point_lines.started(repr(job[0]))", "point_lines.started(job[0])"), "g4")

    def test_passes_a_bound_name(self):
        _imp_red(self, self._sub(self.pp, "    point_lines.started(repr(job[0]))\n",
                                 "    x = job[0]\n    point_lines.started(x)\n"), "g4")

    def test_passes_an_attribute(self):
        _imp_red(self, self._sub(self.pp, "initializer=_line_buffered", "initializer=point_lines.line_buffered"), "g4")

    def test_try_returning_none(self):
        _imp_red(self, self._sub(self.pp, "    point_lines.started(repr(job[0]))\n",
                                 "    try:\n        point_lines.started(repr(job[0]))\n    except OSError:\n"
                                 "        return None\n"), "g4")

    def test_pass_handler_around_started(self):
        _imp_red(self, self._sub(self.pp, "    point_lines.started(repr(job[0]))\n",
                                 "    try:\n        point_lines.started(repr(job[0]))\n    except OSError:\n"
                                 "        pass\n"), "g4")

    def test_line_buffered_handler_returns(self):
        _imp_red(self, self._sub(self.pp, "    except (AttributeError, ValueError):\n        pass\n",
                                 "    except (AttributeError, ValueError):\n        return None\n"), "g4")

    def test_line_buffered_tuple_widened(self):
        _imp_red(self, self._sub(self.pp, "except (AttributeError, ValueError):",
                                 "except (AttributeError, ValueError, OSError):"), "g4")

    # g4, post-freeze note 2: _one's try/finally
    def test_one_gains_except(self):
        _imp_red(self, self._sub(self.pp, "        return _FN(*job)\n    finally:\n",
                                 "        return _FN(*job)\n    except Exception:\n        return None\n    finally:\n"),
                 "g4")

    def test_one_gains_else(self):
        _imp_red(self, self._sub(self.pp, "        return _FN(*job)\n    finally:\n",
                                 "        _FN(*job)\n    except Exception:\n        raise\n    else:\n        pass\n"
                                 "    finally:\n"), "g4")

    def test_one_finally_second_statement(self):
        _imp_red(self, self._sub(self.pp, "        point_lines.ended(repr(job[0]), time.time() - t0)\n",
                                 "        point_lines.ended(repr(job[0]), time.time() - t0)\n        t0 = 0\n"), "g4")

    def test_one_body_second_statement(self):
        _imp_red(self, self._sub(self.pp, "        return _FN(*job)\n    finally:\n",
                                 "        t0 = 0\n        return _FN(*job)\n    finally:\n"), "g4")

    def test_one_form_in_another_function(self):
        extra = ("\n\ndef _two(job):\n    t0 = time.time()\n    try:\n        return _FN(*job)\n    finally:\n"
                 "        point_lines.ended(repr(job[0]), time.time() - t0)\n")
        _imp_red(self, self.pp + extra, "g4")

    def test_one_body_other_single_statement(self):              # 68 H3: mutate each part
        _imp_red(self, self._sub(self.pp, "        return _FN(*job)\n    finally:\n",
                                 "        return _FN(job)\n    finally:\n"), "g4")

    def test_one_body_assignment(self):
        _imp_red(self, self._sub(self.pp, "        return _FN(*job)\n    finally:\n",
                                 "        x = _FN(*job)\n    finally:\n"), "g4")

    def test_one_finally_other_call(self):
        _imp_red(self, self._sub(self.pp, "        point_lines.ended(repr(job[0]), time.time() - t0)\n",
                                 "        point_lines.started(repr(job[0]))\n"), "g4")

    def test_one_inside_outer_try(self):                         # r2 H1 a
        a = "    try:\n        return _FN(*job)\n    finally:\n        point_lines.ended(repr(job[0]), time.time() - t0)\n"
        b = ("    try:\n        try:\n            return _FN(*job)\n        finally:\n"
             "            point_lines.ended(repr(job[0]), time.time() - t0)\n    except OSError:\n        return None\n")
        _imp_red(self, self._sub(self.pp, a, b), "g4")

    def test_with_suppress_around_started(self):                 # r2 H1 b
        _imp_red(self, self._sub(self.pp, "    point_lines.started(repr(job[0]))\n",
                                 "    with contextlib.suppress(OSError):\n        point_lines.started(repr(job[0]))\n"),
                 "a with encloses")

    def test_with_unknown_manager_around_ended(self):            # fail closed on a manager the guard cannot know
        _imp_red(self, self._sub(self.pp, "        point_lines.ended(repr(job[0]), time.time() - t0)\n",
                                 "        with open('/dev/null'):\n"
                                 "            point_lines.ended(repr(job[0]), time.time() - t0)\n"), "a with encloses")

    # pfn-2 item 4: own-function calls
    def test_own_call_benign_started_to_say(self):
        self.assertIn("    say(", self.pl)
        self.assertEqual(check_own_calls(ast.parse(self.pl), {"say", "started", "ended", "line_buffered"}, "p"), [])

    def test_own_call_self_cycle(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n", "    sys.stdout.flush()\n    say(NEWLINE)\n"),
                  "cycle")

    def test_own_call_two_cycle(self):
        _leaf_red(self, self._sub(self.pl, "    sys.stdout.flush()\n",
                                  "    sys.stdout.flush()\n    started(NEWLINE)\n"), "cycle")

    def test_own_call_parameter_shadow(self):
        _leaf_red(self, self._sub(self.pl, "def started(label):", "def started(label, say):"), "shadowed")

    def test_own_call_local_rebinding(self):
        _leaf_red(self, self._sub(self.pl, "def started(label):\n", "def started(label):\n    say = NEWLINE\n"),
                  "shadowed")

    # g5
    def test_second_member_failing_g1(self):
        bad = "import process_state\n"
        self.assertTrue(any("g1" in g for g in check_leaf(bad, "second")))

    # g6
    def test_new_marker_holder_without_step(self):
        got = check_readers({"engine/new_reader.py": ["점 시작"]}, set())
        self.assertTrue(got and "g6" in got[0], got)

    def test_new_marker_name_import_without_step(self):
        got = check_readers({"engine/new_reader2.py": ["START_MARK", "import"]}, set())
        self.assertTrue(got and "g6" in got[0], got)


class TestBehaviour(unittest.TestCase):
    """A str subclass returned by a job's __repr__ runs none of its methods inside point_lines (r2's add-on on ed. 5);
    a stdout without reconfigure still lets a pool start; no-op point_lines gives the same results."""

    def test_str_subclass_runs_no_method(self):
        import io
        sys.path.insert(0, str(REPO / "engine"))
        import parallel_points
        calls = []

        class S(str):
            def __format__(self, spec):
                calls.append("format")
                return str.__format__(self, spec)

            def __radd__(self, other):
                calls.append("radd")
                return other + str(self)

            def __add__(self, other):
                calls.append("add")
                return str(self) + other

            def encode(self, *a, **k):
                calls.append("encode")
                return str.encode(self, *a, **k)

        class J:
            def __repr__(self):
                return S("job-x")

        saved, saved_fn = sys.stdout, parallel_points._FN
        buf = io.StringIO()
        sys.stdout, parallel_points._FN = buf, (lambda j: 5)
        try:
            got = parallel_points._one((J(),))
        finally:
            sys.stdout, parallel_points._FN = saved, saved_fn
        self.assertEqual(got, 5)
        self.assertEqual(calls, [])
        self.assertIn("점 시작 — job-x · pid ", buf.getvalue())
        self.assertIn("점 끝 — job-x · ", buf.getvalue())

    def test_stdout_without_reconfigure(self):
        sys.path.insert(0, str(REPO / "engine"))
        import parallel_points

        class W:
            def write(self, s):
                return len(s)

            def flush(self):
                pass

        saved = sys.stdout
        sys.stdout = W()
        try:
            parallel_points._line_buffered()                     # no raise, as today
            got = parallel_points.solve_points(lambda a, b: a * b, [(1, 2), (3, 4), (5, 6)], 2)
        finally:
            sys.stdout = saved
        self.assertEqual(got, [2, 12, 30])

    def test_noop_point_lines_same_results(self):
        sys.path.insert(0, str(REPO / "engine"))
        import io
        import parallel_points
        import point_lines
        jobs = [(1.5, 2), (3.25, 4), (5.0, 6)]
        fn = (lambda a, b: (a ** b, a / b))
        saved = sys.stdout
        sys.stdout = io.StringIO()
        try:
            a = parallel_points.solve_points(fn, jobs, 1)
            keep = (point_lines.started, point_lines.ended)
            point_lines.started = lambda *x: None
            point_lines.ended = lambda *x: None
            try:
                b = parallel_points.solve_points(fn, jobs, 1)
            finally:
                point_lines.started, point_lines.ended = keep
        finally:
            sys.stdout = saved
        self.assertEqual([tuple(x.hex() for x in r) for r in a], [tuple(x.hex() for x in r) for r in b])


if __name__ == "__main__":
    unittest.main()
