# 몸 파일의 모든 칸에 종류가 있는지, 두 읽는 곳(풀이기 변환기 · 층 엔진)이 틀린 값을 그 칸 이름으로 거절하는지 보는 시험 (보드 2-91)
"""Board 2-91 (pc/ea-kernel/2-91/registration.frozen.md 0729032c, C2, C3, C6, C7; bindings B7 to B9). No solve.

The guard compares the names the two v1 readers use, read from their source, with the schema's table of kinds. A name
put together while running is caught by `from_v1.Inputs` only, when that line runs."""
import ast
import copy
import math
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))
import body_stack as bs                                     # noqa: E402
from solver import body as bd, from_v1 as fv, validate as vd   # noqa: E402
from solver.result import Refusal                           # noqa: E402

BODIES = ROOT / "engine" / "bodies"
FIXTURE = ROOT / "engine" / "test_fixtures" / "earth_stagnant_test_only.yaml"
NAN, INF = math.nan, math.inf
TRIO = {"grade": "declared", "source": "s", "counter_evidence_searched": "c"}
SHAPES = {"number", "number_or_block", "block", "bool", "text", "enum", "record", "numbers", "shares", "texts", "text_map"}


def doc(name="mars"):
    return yaml.safe_load((FIXTURE if name == "fixture" else BODIES / f"{name}.yaml").read_text(encoding="utf-8"))


def put(d, path, v):
    """`path` under `inputs`, dotted; the last name may be new."""
    x = d["inputs"]
    *up, last = path.split(".")
    for k in up:
        x = x[k]
    x[last] = v
    return d


def written(d, call):
    with tempfile.TemporaryDirectory() as t:
        p = Path(t) / "body.yaml"
        p.write_text(d if isinstance(d, str) else yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return call(p)


def solver_says(d, records=False):
    out = written(d, lambda p: fv.load_v1(str(p), silicate_records=records)[0])
    return f"{out.where} {out.text}" if isinstance(out, Refusal) else None


def engine_says(d, call=bs._checked):
    try:
        written(d, call)
    except bs.Refused as e:
        return str(e)
    return None


class TBothReaders(unittest.TestCase):
    def refused(self, d, *words, solver=True, engine=True):
        for name, said in ([("solver", solver_says(d)), ("solver, records", solver_says(d, True))] if solver else []) \
                + ([("layer engine", engine_says(d))] if engine else []):
            self.assertIsNotNone(said, f"{name} took it: {words}")
            for w in words:
                self.assertIn(w, said, name)
            if name == "layer engine":
                self.assertIn("the layer engine's reader", said)

    def test_control_the_shipped_files(self):
        for name in ("mars", "venus", "earth", "pandora", "dante_fixture"):
            self.assertIsNone(solver_says(doc(name)), name)
            self.assertIsNone(solver_says(doc(name), True), name)
            self.assertIsNone(engine_says(doc(name)), name)
        self.assertIsNone(engine_says(doc(), bs.read))
        self.assertIsNone(engine_says(doc("fixture"), bs.read))

    def test_c3_the_lead_example(self):
        for k in ("melt_extraction_below_pa", "delta_t_sol", "crust_reference_fraction"):
            path = f"thermal_evolution.melting.{k}.value"
            said = engine_says(put(doc(), path, NAN), bs.read)
            self.assertIn(path, said or "taken")

    def test_c2_numbers(self):
        """Every number of every kind: a value that is none, and one outside each bound, named at its full path."""
        places = number_places()
        self.assertGreaterEqual(len(places), 58)                           # the shipped files' numbers, so an empty list is no pass
        for path, name, dom in places:
            bad = [NAN, INF, -INF, True, "x", [1.0], {"a": 1}]
            for op, b in dom.items():
                bad.append({"gt": b, "ge": b - 1.0, "lt": b, "le": b + 1.0}[op])
            for v in bad:
                with self.subTest(path=path, value=v):
                    self.refused(put(doc(name), path, v), path.removesuffix(".value"))

    def test_c2_the_old_domains(self):
        for path, v in (("age_gyr", -1.0), ("surface_temperature_k.value", -5.0), ("radiogenic_concentration.U_ppb", -3.0),
                        ("thermal_evolution.mantle.cp.value", -1200.0), ("core_initial_temperature", 0.0)):
            self.refused(put(doc(), path, v), path)

    def test_c2_lists_of_numbers(self):
        for k, good in (("solidus_low", [1.0, 0.0, 0.0]), ("solidus_high", [1.0, 0.0, 0.0]), ("liquidus", [1.0, 0.0, 0.0, 0.0]),
                        ("solidus_top", [1.0, 1.0, 0.0])):
            path = f"thermal_evolution.melting.{k}.value"
            self.assertIsNone(engine_says(put(doc(), path, good)))
            for bad in (good[:-1], good + [1.0], good[:-1] + [NAN], good[:-1] + [True], [0.0] + good[1:], [], 5, "x"):
                with self.subTest(key=k, value=bad):
                    self.refused(put(doc(), path, bad), path)
        self.refused(put(doc(), "thermal_evolution.melting.solidus_top.value", [1.0, 0.0, 0.0]), "solidus_top.value[1]")

    def test_c2_bands(self):
        for k, unit_ok in (("rock_density", [2500.0, 2900.0]), ("porosity", [0.0, 0.2])):
            path = f"crust_grounding.{k}"
            for blk in ({"band": unit_ok}, {"value": unit_ok[1]}, {"value": unit_ok[1], "band": unit_ok}):
                self.assertIsNone(solver_says(put(doc(), path, {**blk, **TRIO})))
            for band in (unit_ok[::-1], unit_ok[:1], unit_ok + [1.0], [unit_ok[0], NAN], [unit_ok[0], True], [-1.0, unit_ok[1]], 5,
                         {"lo": unit_ok[0], "hi": unit_ok[1]}):
                with self.subTest(key=k, band=band):
                    self.refused(put(doc(), path, {"band": band, **TRIO}), f"{path}.band")
            self.refused(put(doc(), path, dict(TRIO)), path)               # neither a value nor a band
            self.refused(put(doc(), path, {"band": unit_ok}), path)         # no source

    def test_c2_names(self):
        for name, holder in (("mars", ""), ("mars", "thermal_evolution."), ("mars", "thermal_evolution.mantle."),
                             ("mars", "thermal_evolution.crust."), ("mars", "thermal_evolution.core."),
                             ("mars", "thermal_evolution.melting."), ("mars", "thermal_evolution.mantle.k."),
                             ("mars", "radiogenic_concentration."), ("earth", "radiogenic_concentration.alternative."),
                             ("mars", "crust_grounding."), ("mars", "crust_grounding.origin."),
                             ("mars", "crust_grounding.rock_density."), ("mars", "tectonic_regime."),
                             ("mars", "core_light_elements."), ("mars", "surface_temperature_k.")):
            with self.subTest(holder=holder):
                self.refused(put(doc(name), holder + "foo", 5), f"{holder}foo")
        for right, wrong in (("thermal_evolution.melting.solidus_top", "solidus_topp"), ("thermal_evolution.crust.enrichment", "enrichmnt")):
            d = doc()
            *up, last = right.split(".")
            x = d["inputs"][up[0]][up[1]]
            x[wrong] = x.pop(last)
            self.refused(d, ".".join(up + [wrong]), f"'{last}'")
        self.refused(put(doc(), "core_light_elements.value.Sx", 0.1), "core_light_elements.value", "'Sx'")
        self.refused(put(doc(), "mantle_composition.value.SiO", 1.0), "mantle_composition.value", "'SiO'")

    def test_c2_words(self):
        for name, path in (("mars", "body_class"), ("mars", "tectonic_regime.value"), ("mars", "light_element_fixing.value"),
                           ("mars", "crust_grounding.density_kind"), ("mars", "crust_grounding.crust_class"),
                           ("mars", "crust_grounding.pore_fill"), ("mars", "crust_grounding.origin.thickness"),
                           ("mars", "crust_grounding.origin.density"), ("earth", "composition_intent"),
                           ("mars", "thermal_evolution.mantle.k.grade")):
            for v in ("no such word", 5, ["a"], {"a": 1}):
                with self.subTest(path=path, value=v):
                    self.refused(put(doc(name), path, v), path)

    def test_c2_the_document_s_own_keys(self):
        for k in ("name", "kind"):
            for v in ([1], 5, None, {"a": 1}):
                d = doc()
                d[k] = v
                self.refused(d, f"'{k}'")
        d = doc()
        d["parent"] = ["x"]
        self.refused(d, "'parent'")
        for k, v in (("age_gyr", {"a": 1}), ("foo", 5), ("foo", "km")):
            d = doc()
            d["units"][k] = v
            self.refused(d, f"units.{k}")
        d = doc()
        d["units"] = None                                                  # absent
        self.assertIsNone(solver_says(d))
        self.assertIsNone(engine_says(d))

    def test_c2_a_key_written_twice(self):
        text = (BODIES / "mars.yaml").read_text(encoding="utf-8")
        for line, twice in (("  age_gyr: 4.54\n", "  age_gyr: 4.54\n  age_gyr: 1.0\n"), ("  thermal_evolution:\n", "  thermal_evolution:\n    core: 1\n")):
            self.assertEqual(text.count(line), 1)
            self.refused(text.replace(line, twice), "한 번 더 나온다", "age_gyr" if "age" in line else "core")

    def test_c2_differentiated(self):
        for v in ("no", 5, None, {"value": "no", **TRIO}, {"value": False}):
            self.refused(put(doc(), "differentiated", v), "differentiated", solver=False)
        for v in (False, {"value": False, **TRIO}):
            d = put(doc(), "differentiated", v)
            self.assertIn("`inputs.differentiated` is false: the layer integrator needs a core", engine_says(d, bs.read))
        for v in (True, False):                                            # the solver takes it in no form
            self.refused(put(doc(), "differentiated", v), "모르는 키 'differentiated'", engine=False)
        self.assertIsNone(engine_says(put(doc(), "differentiated", True), bs.read))

    def test_b7_test_only(self):
        d = doc("fixture")
        self.assertIn("test_only", d["inputs"]["tectonic_regime"])
        self.assertIsNone(engine_says(d, bs.read))
        self.refused(d, "tectonic_regime.test_only", engine=False)
        self.refused(put(d, "tectonic_regime.test_only", 5), "tectonic_regime.test_only", solver=False)

    def test_b9_core_material(self):
        d = put(doc("earth"), "core_material", "unobtainium")
        self.refused(d, "body.yaml.inputs.core_material", "unobtainium", engine=False)      # the engine's reader has no resolver
        got = written(d, lambda p: fv.load_v1(str(p), materials=None)[0])
        self.assertIsInstance(got, bd.Body)
        for v in (5, ["a"], {"a": 1}, None):
            self.refused(put(doc("earth"), "core_material", v), "core_material")

    def test_views(self):
        for v in ({"mantle": 5}, {}, "x", ["a"]):
            d = put(doc("venus"), "crust_inversion_x0_records.views", v)
            self.refused(d, "crust_inversion_x0_records.views", "crust_x0_route")

    def test_c6_sulphur(self):
        self.refused(put(doc(), "core_light_elements.value.O", "fit"), "only S can be fitted", "core_light_elements.value.O")
        self.refused(put(doc(), "core_light_elements.fit", "S"), "core_light_elements.fit", "true/false")
        self.refused(put(doc(), "core_light_elements.fit", False), "core_light_elements.fit agrees with core_light_elements.value")
        for s in (0.15, 0.30):
            d = put(doc(), "core_light_elements.value.S", s)
            self.refused(d, "core_light_elements.fit agrees with core_light_elements.value")       # fit: true is still there
            d["inputs"]["core_light_elements"]["fit"] = False
            self.refused(d, "a declared S does not go with crust_inversion_x0", f"core_light_elements.value.S is {s}")
            del d["inputs"]["core_light_elements"]["fit"]
            self.refused(d, "a declared S does not go with crust_inversion_x0")
        d = doc()
        del d["inputs"]["core_light_elements"]["fit"]                       # a missing flag means nothing
        self.assertIsNone(solver_says(d))
        for el in ("H", "Ni"):                                             # owner, 8 December
            self.refused(put(doc(), f"core_light_elements.value.{el}", 0.001), "core_light_elements.value", f"'{el}'")


def number_places():
    """(path, body file that has it, domain) of every number the shipped files hold under a kind with one."""
    out, seen = [], set()

    def add(path, v, spec, name):
        shape = spec["shape"]
        if shape == "record":
            for k, x in v.items():
                if k in spec["fields"]:
                    add(f"{path}.{k}", x, spec["fields"][k], name)
        elif shape == "number" or shape in ("block", "number_or_block") and spec.get("value_shape", "number") == "number":
            if isinstance(v, dict) and "value" not in v:
                return
            p = f"{path}.value" if isinstance(v, dict) else path
            if p not in seen:
                seen.add(p)
                out.append((p, name, dict(spec.get("domain", {}))))
        elif spec.get("value_shape") == "shares":
            for c, x in v["value"].items():
                if x != "fit" and f"{path}.value.{c}" not in seen:
                    seen.add(f"{path}.value.{c}")
                    out.append((f"{path}.value.{c}", name, dict(spec["domain"])))
    for name in ("mars", "venus", "earth", "pandora", "dante_fixture"):
        for k, v in doc(name)["inputs"].items():
            add(k, v, fv.input_specs()[k], name)
    return out


# ── the guard (C7) ───────────────────────────────────────────────────────────────────────────────────────────
#: the names under which each reader holds checked inputs, as they stand in its source → where they lie in the table
HOLDERS = {"from_v1": {"inp": (), "doc['inputs']": ()},
           "body_stack": {"inp": (), "te": ("thermal_evolution",), "rc": ("radiogenic_concentration",)}}
#: a function that takes a holder under another name: its callers are read instead
INNER = {"from_v1": set(), "body_stack": {"_declared"}}
SCHEMA = fv.thaw(vd.SCHEMA)


def _table(schema, reader):
    specs = {**schema["inputs"], **schema["v1_layer_keys"]}
    if reader == "body_stack":
        specs.update(schema["layer_engine_only"]["inputs"])
    return specs


def _constants(tree):
    out = {}
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name):
            v = n.value.args[0] if isinstance(n.value, ast.Call) and n.value.args else n.value
            try:
                out[n.targets[0].id] = ast.literal_eval(v)
            except ValueError:
                pass
    return out


def names_read(src, reader):
    """[(path of the holder, key or None when it cannot be read from the source, line)] for each use of a holder."""
    tree = ast.parse(src)
    const, found = _constants(tree), []

    def items(node, i):
        """The words a loop variable takes: from a literal, or from a constant of the module."""
        if isinstance(node, ast.Name) and node.id in const:
            got = const[node.id]
            return [x if i is None else x[i] for x in got]
        if isinstance(node, (ast.Tuple, ast.List)):
            els = node.elts if i is None else [e.elts[i] for e in node.elts]
            return [e.value for e in els if isinstance(e, ast.Constant)] if all(isinstance(e, ast.Constant) for e in els) else None
        return None

    def visit(node, bound):
        if isinstance(node, ast.FunctionDef) and node.name in INNER[reader]:
            return
        bound = dict(bound)
        loops = [node] if isinstance(node, ast.For) else getattr(node, "generators", [])
        for lp in loops:
            tg = lp.target.elts if isinstance(lp.target, ast.Tuple) else [lp.target]
            for i, t in enumerate(tg):
                if isinstance(t, ast.Name):
                    bound[t.id] = items(lp.iter, i if isinstance(lp.target, ast.Tuple) else None)
        use = None
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load):
            use = (node.value, node.slice)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("get", "record") and node.args:
            use = (node.func.value, node.args[0])
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in INNER[reader]:
            use = (node.args[0], node.args[1])
        elif isinstance(node, ast.Compare) and isinstance(node.ops[0], (ast.In, ast.NotIn)):
            use = (node.comparators[0], node.left)
        if use and ast.unparse(use[0]) in HOLDERS[reader]:
            key = use[1]
            words = [key.value] if isinstance(key, ast.Constant) else (
                bound[key.id] if isinstance(key, ast.Name) and key.id in bound else
                [const[key.id]] if isinstance(key, ast.Name) and key.id in const else None)
            for w in words if words is not None else [None]:
                found.append((HOLDERS[reader][ast.unparse(use[0])], w, node.lineno))
        for c in ast.iter_child_nodes(node):
            visit(c, bound)
    visit(tree, {})
    return found, const


def raw_inputs(src):
    """The lines that take the unchecked `inputs` by `.get("inputs")`; only the question «is it a mapping» may (55, n1)."""
    tree = ast.parse(src)
    asked = {id(n.args[0]) for n in ast.walk(tree)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "isinstance"}
    return [n.lineno for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args
            and isinstance(n.args[0], ast.Constant) and n.args[0].value == "inputs" and id(n) not in asked]


def faults(sources, schema):
    out = []

    def kinds(path, spec):
        if spec.get("shape") not in SHAPES:
            out.append(f"{path}: shape {spec.get('shape')!r} is not a kind")
        if spec.get("value_shape", "number") not in SHAPES - {"block", "number_or_block", "record"}:
            out.append(f"{path}: value_shape {spec['value_shape']!r} is not a kind")
        extra = spec.get("extra_fields", {})
        if not isinstance(extra, dict):
            out.append(f"{path}: extra_fields without kinds")
            extra = {}
        for k, s in {**spec.get("fields", {}), **extra}.items():
            kinds(f"{path}.{k}", s)
        if spec.get("shape") == "record" and not spec.get("fields"):
            out.append(f"{path}: a record without fields")
        for m in spec.get("meta", ()):
            if m not in vd.TEXT_FIELDS:
                out.append(f"{path}.{m}: a name without a kind")
    only = schema["layer_engine_only"]
    for part in (schema["inputs"], schema["v1_layer_keys"], only["inputs"], *only["extra_fields"].values()):
        for k, s in part.items():
            kinds(k, s)
    for reader, src in sources.items():
        out += [f"{reader}:{line}: the unchecked inputs taken by .get" for line in raw_inputs(src)]
        table = _table(schema, reader)
        found, const = names_read(src, reader)
        if not found:
            out.append(f"{reader}: no key read at all, the guard is blind")
        for holder, key, line in found:
            at = table
            for h in holder:
                at = at[h].get("fields", {}) if h in at else {}
            if key is None:
                out.append(f"{reader}:{line}: a key the source does not name")
            elif key not in at:
                out.append(f"{reader}:{line}: {'.'.join(holder + (key,))} has no kind")
        if reader == "from_v1":
            for k in [*const["LAYER_KEYS"], *(k for ks in const["BRANCH_KEYS"].values() for k in ks)]:
                if k not in table:
                    out.append(f"from_v1: {k} has no kind")
        else:
            te = table["thermal_evolution"]["fields"]
            for g, k in [(g, k) for g, ks in const["FIELDS"].items() for k in ks] + list(const["OPTIONAL"]):
                if k not in te.get(g, {}).get("fields", {}):
                    out.append(f"body_stack: thermal_evolution.{g}.{k} has no kind")
    return out


class TGuard(unittest.TestCase):
    SOURCES = {"from_v1": (ROOT / "solver" / "from_v1.py").read_text(encoding="utf-8"),
               "body_stack": (ROOT / "engine" / "body_stack.py").read_text(encoding="utf-8")}

    def test_every_key_the_readers_use_has_a_kind(self):
        self.assertEqual(faults(self.SOURCES, SCHEMA), [])

    def test_planted_a_new_key_in_each_reader(self):
        for reader, old, new, key in (
                ("from_v1", 'cls = inp.get("body_class")', 'cls = inp.get("body_clas")', "body_clas"),
                ("body_stack", '_declared(inp, "age_gyr", "inputs")', '_declared(inp, "age_myr", "inputs")', "age_myr"),
                ("body_stack", '"core": ("cp", "epsilon")', '"core": ("cp", "epsilon", "k")', "thermal_evolution.core.k"),
                ("from_v1", 'if "crust_thickness_km" not in inp:', 'if "crust_km" not in inp:', "crust_km")):
            src = self.SOURCES[reader]
            self.assertEqual(src.count(old), 1, old)
            got = faults({**self.SOURCES, reader: src.replace(old, new)}, SCHEMA)
            self.assertEqual(len(got), 1, got)
            self.assertIn(f"{key} has no kind", got[0])

    def test_planted_a_key_the_source_does_not_name(self):
        src = self.SOURCES["from_v1"].replace('cls = inp.get("body_class")', 'cls = inp.get("body" + "_class")')
        self.assertTrue(any("does not name" in f for f in faults({**self.SOURCES, "from_v1": src}, SCHEMA)))

    def test_planted_the_unchecked_inputs(self):
        for reader, old, new in (("from_v1", 'cls = inp.get("body_class")', 'cls = doc.get("inputs")["body_clas"]'),
                                 ("from_v1", 'cls = inp.get("body_class")', 'cls = doc.get("inputs", {}).get("body_clas")'),
                                 ("body_stack", '_declared(inp, "age_gyr", "inputs")', '_declared(doc.get("inputs"), "age_gyr", "inputs")')):
            src = self.SOURCES[reader]
            self.assertEqual(src.count(old), 1, old)
            got = faults({**self.SOURCES, reader: src.replace(old, new)}, SCHEMA)
            self.assertTrue(any("unchecked inputs" in f for f in got), got)

    def test_planted_a_kind_taken_out(self):
        for drop, key in ((lambda s: s["v1_layer_keys"].pop("core_material"), "core_material"),
                          (lambda s: s["inputs"].pop("age_gyr"), "age_gyr"),
                          (lambda s: s["inputs"]["thermal_evolution"]["fields"]["core"]["fields"].pop("epsilon"), "core.epsilon"),
                          (lambda s: s["inputs"]["radiogenic_concentration"]["fields"].pop("U_ppb"), "radiogenic_concentration.U_ppb"),
                          (lambda s: s["layer_engine_only"]["inputs"].pop("differentiated"), "differentiated")):
            s = copy.deepcopy(SCHEMA)
            drop(s)
            self.assertTrue(any(f"{key} has no kind" in f for f in faults(self.SOURCES, s)), key)

    def test_planted_any(self):
        for at in (lambda s: s["inputs"]["crust_grounding"]["fields"]["origin"], lambda s: s["v1_layer_keys"]["core_material"]):
            s = copy.deepcopy(SCHEMA)
            at(s)["shape"] = "any"
            self.assertTrue(any("'any' is not a kind" in f for f in faults(self.SOURCES, s)))
        s = copy.deepcopy(SCHEMA)
        s["inputs"]["radiogenic_concentration"]["meta"].append("override2")
        self.assertTrue(any("override2: a name without a kind" in f for f in faults(self.SOURCES, s)))

    def test_no_other_door(self):
        inp = fv.check_v1(doc(), "mars.yaml")
        for ask in (lambda: inp["foo"], lambda: inp.get("foo", 1), lambda: "foo" in inp, lambda: inp["differentiated"],
                    lambda: inp.record("thermal_evolution").record("core")["k"]):
            with self.assertRaisesRegex(fv.NoKind, "has no kind"):
                ask()


if __name__ == "__main__":
    unittest.main()
