# bulk: 블록이 검증기를 지나 오늘의 층·닫힘이 되는지 시험 — 비트 동일 관문·프리셋 대조·화성(b2)·지구(a)·거절 (layers S1)
"""layers S1 registration 1346ffc6 §4, tests 1–5 (6–8 live in test_partition, test_b4_input and the guards).

Run from the worktree root:  python -m unittest solver.tests.test_bulk_validate
No test here solves a body except through the switch check at solve's entry (§2.4), which returns before any solve.
"""
import copy
import dataclasses
import hashlib
import json
import math
import types
import unittest
from pathlib import Path

import yaml

from solver import context, crust_x0, from_v1 as fv, material_assemblage as ma, partition as pt, refusals as rf, result as rs
from solver import solve as sv, validate as vd
from solver.tests import test_partition as tp   # the module, not its TestCase (S1 note 2 n1: no double collection)

ROOT = Path(__file__).resolve().parents[2]
CANON = Path(__file__).resolve().parent / "fixtures" / "bulk_s1_body_canon.json"
E_TRIO = {"source_kind": "measured", "grade": "literature", "counter_evidence_searched": "test fixture"}
#: Mars's radius as a measured block (68's note on the S1 clear: mars.yaml's radius_earth is a bare 0.5320 with no
#: grade or source). Rivoldini+ 2011 (2011Icar..213..451R, cached), PDF p. 8, the mean radius «3389.5 ± 0.2» km;
#: 3389.5 / 6371 = 0.532020… R⊕ (6371 km: validate.EARTH_RADIUS_M). Khan+ 2022 PDF p. 13 prints the same 3389.5 km.
MARS_RADIUS = {"value": 3389.5 / 6371.0, "grade": "measured",
               "source": "2011Icar..213..451R (cached) PDF p. 8: Mars mean radius «3389.5 ± 0.2» km; / 6371 km",
               "counter_evidence_searched": "Khan+ 2022 (2022E_PSL.57817330K, cached) PDF p. 13 prints 3389.5 km"}
#: crust step 5 (crust-s5-prereg.frozen.md G3, note 2): the bodies that declare the crust; BitIdentity compares their
#: crust-free form (crust_x0.load_without_crust) with the base, and PresetAndMaterials compares the bulk forms (which carry
#: no crust key) with it
CRUSTED = frozenset({"earth.yaml", "mars.yaml", "venus.yaml"})
#: board 2-81: Mars's crust-free Body with its two new melting-curve entries (solidus_top, valid_to_gpa), their words too;
#: without the two it is still the base's digest in the fixture
MARS_WITH_CURVE_ENTRIES = "762a08663953368752d294affc6aa2ee1ebafb7615f9e63ea967e35fbbd97f96"
#: the same with board 2-85's two start temperatures of the layer engine beside them: mars.yaml as it stands
MARS_WITH_STARTS = "f4a2ff8b248be742d65ecedd7a3fdd9f3e61599e7131193ec1ec4b8bcb115d55"
MARS_RECORD_KEY = "19e84b63bac74c9a"            # silicate_slb_mars_khan2022's composition key (S1 §4.3)


def mats():
    return vd.production_materials(vd.PRODUCTION)


def v1_doc(stem):
    return yaml.load((ROOT / "engine" / "bodies" / f"{stem}.yaml").read_text(encoding="utf-8"), Loader=fv._V1Loader)


def v2_of(stem, crust=True):
    doc = v1_doc(stem)
    if not crust:                       # crust step 5: the bulk grammar has no crust key, so its twin is the crust-free body
        for k in crust_x0.CRUST_KEYS:
            doc["inputs"].pop(k, None)
            doc.get("units", {}).pop(k, None)
    out = fv.from_v1(doc, stem)
    return copy.deepcopy(fv.thaw(out[0]))


def khan_elements():
    """S0 test 3's construction: Khan 2022 Table 1 mantle × 0.75 + the core × 0.25 (mars.yaml's S/O/C split)."""
    mass = pt.BULK["atomic_mass_g_mol"]
    by = {v[0]: (k, v[1], v[2]) for k, v in pt.BULK["oxides"].items()}
    s = math.fsum(tp.Mars.MANTLE.values())
    el = {}
    for ox, w in tp.Mars.MANTLE.items():
        k, n_cat, n_o = by[ox]
        m = 0.75 * w / s
        cat = m * n_cat * mass[k] / (n_cat * mass[k] + n_o * mass["O"])
        el[k] = el.get(k, 0.0) + cat
        el["O"] = el.get("O", 0.0) + m - cat
    for k, x in tp.Mars.CORE.items():
        el[k] = el.get(k, 0.0) + 0.25 * x
    return el


def mars_doc(radius=MARS_RADIUS, core_light=None):
    el = khan_elements()
    return {"name": "bulk_mars", "kind": "planet", "inputs": {"mass_earth": 0.107, "radius_earth": radius},
            "bulk": {"elements": el, "source": "Khan+ 2022 round trip (S0 test 3)", **E_TRIO,
                     "params": {"fe_metal_fraction": 0.25 * 0.816 / el["Fe"], "core_material": "fe_alloy_2a",
                                "core_light": core_light or {"S": 0.130, "O": 0.04, "C": 0.014}}}}


def earth_doc(**inputs):
    b, _ = tp.wang_bulk()
    b = {**b, **E_TRIO}
    return {"name": "bulk_earth", "kind": "planet", "inputs": {"mass_earth": 1.0, **inputs}, "bulk": b}


def before_the_lid(body):
    """A Body's plain form without the two fields the lid registration added: the digests below were taken before it.
    `no_lid` goes whatever it says (it is text for the note). `derived` goes only when empty, so a derived lid shows."""
    x = rs.plain(body)
    x.pop("no_lid", None)
    for l in x.get("layers", ()):
        if l.get("extent") and l["extent"].get("derived", 0) is None:
            l["extent"].pop("derived")
    return x


def refused(tc, got, rid):
    tc.assertIsInstance(got, rs.Refusal, f"expected {rid}, got a {type(got).__name__}")
    tc.assertEqual(got.id, rid, got.text)
    return got


class BitIdentity(unittest.TestCase):
    """Test 1 (gate): every v1 body and every v2 test doc validates to the same Body as at ea3ae617 (the fixture is
    NearStars-artifacts rewrite/layers/s1/body_canon.py, blob 657769a3, run on a clean ea3ae617 worktree).
    Mars to the record (registration §1 item 5, M4): mars.yaml's digest is the one predicted before the run — the base
    tree's Mars Body with only its core Layer's material replaced by fe_alloy_2a (the adapter, item 1). The docs' digests
    do not move: the test fixtures that named the old id fe_core_light (test_b4_input's two, test_fix_a6's one) were
    moved to fe_alloy_2a by its retirement (item 4, a5da5691)."""

    def test_every_body_and_doc_equal_to_the_base(self):
        ref = json.loads(CANON.read_text())
        self.assertEqual(ref["tree"], "ea3ae6173987352ab33537dd0143793df937e901")
        digest = lambda x: hashlib.sha256(rs.canonical(before_the_lid(x)).encode()).hexdigest()   # noqa: E731
        paths = sorted((ROOT / "engine" / "bodies").glob("*.yaml"))
        self.assertEqual(sorted(p.name for p in paths), sorted(ref["bodies"]))
        for p in paths:
            got = fv.load_v1(str(p))
            b = got[0] if isinstance(got, tuple) else got
            if p.name in CRUSTED:          # crust step 5: these declare the crust since the base; their crust-free form is the base's
                doc = yaml.safe_load(p.read_text(encoding="utf-8"))
                self.assertTrue(all(k in doc["inputs"] for k in ("crust_thickness_km", "crust_density")), p.name)
                b = crust_x0.load_without_crust(doc, p.name)
                if p.name == "mars.yaml":  # boards 2-85 and 2-81: entries the base has not, which no solve reads
                    whole, te = b, doc["inputs"]["thermal_evolution"]
                    self.assertEqual(digest(dataclasses.replace(whole, later_tools={})), MARS_WITH_STARTS)
                    for g in ("mantle", "core"):
                        te[g].pop("initial_temperature_top")
                    b = crust_x0.load_without_crust(doc, p.name)
                    self.assertEqual(sv._canonical(b), sv._canonical(whole), p.name)
                    whole, melting = b, te["melting"]
                    for k in ("solidus_top", "valid_to_gpa"):
                        melting.pop(k)
                    b = crust_x0.load_without_crust(doc, p.name)
                    self.assertEqual(sv._canonical(b), sv._canonical(whole), p.name)
                    self.assertEqual(digest(dataclasses.replace(whole, later_tools={})), MARS_WITH_CURVE_ENTRIES)
                # crust grounding stage 1 §1 (6aba7897): the crusted bodies also declare the later-tools record
                # crust_grounding, which the loader carries in Body.later_tools and no solver reads (D-A2-7); the base
                # has none. Compare without it, and show the solve's own canonical does not see it.
                self.assertEqual(sorted(b.later_tools), ["crust_grounding"], p.name)
                lean = dataclasses.replace(b, later_tools={})
                self.assertEqual(sv._canonical(lean), sv._canonical(b), p.name)
                b = lean
            with self.subTest(body=p.name):
                self.assertEqual({"kind": type(b).__name__, "sha256": digest(b)}, ref["bodies"][p.name])
        import importlib
        for mod, want in ref["docs"].items():
            doc = importlib.import_module(f"solver.tests.{mod}").doc()
            # lid registration §4: these documents have a solved radius, a silicate mantle and both temperatures, so they
            # gain a derived lid; with the lid declared away each is the base's Body
            lidded = vd.validate(doc, "<doc>", mats())
            self.assertEqual([l.role for l in lidded.layers].count("lid"), 1, mod)
            b = vd.validate({**doc, "lithosphere": {"source": "none"}}, "<doc>", mats())
            with self.subTest(doc=mod):
                self.assertEqual({"kind": type(b).__name__, "sha256": digest(b)}, want)


class PresetAndMaterials(unittest.TestCase):
    """Test 2: earth and pandora through from_v1 → D; D with bulk (P) or (M) in place of layers + closure validates
    to a Body equal to validate(D)."""

    def swap(self, stem, bulk):
        d = v2_of(stem, crust=False)
        lid = [l for l in d["layers"] if l["role"] == "lid"]
        del d["layers"], d["closure"]
        d["bulk"] = dict(bulk)
        if lid:
            d["bulk"]["lithosphere_thickness_km"] = lid[0]["extent"]["depth_from_surface"]
        return d

    def test_preset_and_materials_equal_from_v1(self):
        m = [{"material": "fe_prem", "mass_fraction": 0.325}, {"material": "silicate", "mass_fraction": 0.675}]
        for stem in ("earth", "pandora"):
            want = rs.canonical(vd.validate(v2_of(stem, crust=False), stem, mats()))
            for bulk in ({"preset": "earth_like"}, {"materials": m}):
                with self.subTest(body=stem, form=next(iter(bulk))):
                    got = vd.validate(self.swap(stem, bulk), stem, mats())
                    self.assertIsInstance(got, vd.bd.Body, getattr(got, "text", ""))
                    self.assertEqual(rs.canonical(got), want)

    def test_control_another_mass_fraction_differs(self):
        m = [{"material": "fe_prem", "mass_fraction": 0.326}, {"material": "silicate", "mass_fraction": 0.674}]
        got = vd.validate(self.swap("earth", {"materials": m}), "earth", mats())
        self.assertIsInstance(got, vd.bd.Body)
        self.assertNotEqual(rs.canonical(got), rs.canonical(vd.validate(v2_of("earth"), "earth", mats())))


class MarsB2(unittest.TestCase):
    """Test 3: Khan's round-trip bulk with a measured radius takes (b2), its mantle key is the shipped record's, and
    the plan's CMF and FeO sit in Khan's printed bands. This replaces design §7 item 2's comparison with today's Mars
    solve, which is held (E18-mars, C59; LAYERS-S1-MARS): no solve output is compared here."""

    @classmethod
    def setUpClass(cls):
        cls.body = vd.validate(mars_doc(), "bulk_mars", mats())

    def test_b2_and_the_record_key(self):
        b = self.body
        self.assertIsInstance(b, vd.bd.Body, getattr(b, "text", ""))
        self.assertEqual((b.closure.kind, b.closure.layer), ("boundary_mass", "core"))
        core, mantle = b.layers[0], b.layers[1]
        self.assertIsNone(core.extent)
        self.assertEqual(core.material, "fe_alloy_2a")             # Mars to the record (D2)
        self.assertEqual(ma.composition_key(dict(mantle.composition.value)), MARS_RECORD_KEY)
        plan = mantle.composition.extra["bulk_plan"]
        self.assertLessEqual(abs(plan["core_mass_fraction"] - 0.250), 0.005)
        self.assertLessEqual(abs(mantle.composition.value["FeO"] - 13.68), 0.43)
        self.assertLessEqual(abs(plan["residual"]), 1e-12)


class EarthForms(unittest.TestCase):
    """Test 4: Wang's bulk validates; a radius block graded `measured` gives (b2), anything else (a). Not solved
    (68 n2): S1 validates this Body only. Its solve would refuse `no_table_for_composition` (S2) with silicate_records
    on, and `input.bulk_needs_silicate_records` with it off; the validation is not a solve claim."""

    R = {"value": 1.0, "grade": "measured", "source": "test", "counter_evidence_searched": "test"}

    def test_measured_radius_takes_b2(self):
        b = vd.validate(earth_doc(radius_earth=dict(self.R)), "bulk_earth", mats())
        self.assertIsInstance(b, vd.bd.Body, getattr(b, "text", ""))
        self.assertEqual(b.closure.kind, "boundary_mass")

    def test_otherwise_a_fully_forward(self):
        """Directing 11-07 / 68 B1: a radius graded `literature` takes (a): closure R, the core's extent the plan's
        CMF to 1e-15, no boundary_mass anywhere. A bare number and no radius do the same."""
        plan = pt.partition(earth_doc()["bulk"], {})
        for case, inputs in (("literature", {"radius_earth": {**self.R, "grade": "literature"}}),
                             ("bare", {"radius_earth": 1.0}), ("none", {})):
            with self.subTest(case=case):
                b = vd.validate(earth_doc(**inputs), "bulk_earth", mats())
                self.assertIsInstance(b, vd.bd.Body, getattr(b, "text", ""))
                self.assertEqual(b.closure.kind, "R")
                self.assertEqual(b.layers[0].extent.kind, "mass_fraction")
                self.assertLessEqual(abs(b.layers[0].extent.value - plan.core_mass_fraction), 1e-15)
                self.assertNotIn("boundary_mass", rs.canonical(b.closure))

    def test_source_kind_on_the_radius_block_refuses(self):
        """Rev 0's unreachable form (68 B1): input blocks take BLOCK_FIELDS only."""
        refused(self, vd.validate(earth_doc(radius_earth={**self.R, "source_kind": "measured"}), "bulk_earth",
                                  mats()), "input.unknown_key")


class Refusals(unittest.TestCase):
    """Test 5: one planted case per S1 id and the expansion's cross checks; the switch's control."""

    def test_bulk_with_layers_refuses(self):
        d = earth_doc()
        d["layers"] = v2_of("earth")["layers"]
        refused(self, vd.validate(d, "x", mats()), "input.cross_field")

    def test_unknown_bulk_key_and_star_derived(self):
        d = earth_doc()
        d["bulk"]["colour"] = "red"
        refused(self, vd.validate(d, "x", mats()), "input.unknown_key")
        d = earth_doc()
        d["bulk"]["source_kind"] = "star_derived"
        refused(self, vd.validate(d, "x", mats()), "input.source_kind_not_built")

    def test_s0_ids_through_the_validator(self):
        d = earth_doc()
        d["bulk"]["elements"]["U"] = -1e-9             # a negative share refuses before the core is drawn
        refused(self, vd.validate(d, "x", mats()), "input.bulk_fractions")
        d = earth_doc()
        d["bulk"]["elements"]["U"] = 1e-6              # every share ≥ 0, the sum off by 1e-6
        refused(self, vd.validate(d, "x", mats()), "input.bulk_fractions")
        d = mars_doc(core_light={"S": 0.20, "O": 0.04, "C": 0.014})
        del d["bulk"]["elements"]["S"]                 # the core must draw S the bulk does not hold
        s = math.fsum(d["bulk"]["elements"].values())
        d["bulk"]["elements"] = {k: v / s for k, v in d["bulk"]["elements"].items()}
        refused(self, vd.validate(d, "x", mats()), "input.bulk_core_draw_short")

    def test_core_light_range(self):
        for cl in ({"S": 0.6, "O": 0.3, "C": 0.1}, {"S": 0.6, "O": 0.3, "C": 0.2}, {"S": -0.01, "O": 0.04, "C": 0.0}):
            with self.subTest(core_light=cl):
                r = refused(self, vd.validate(mars_doc(core_light=cl), "x", mats()), "input.bulk_core_light")
                self.assertAlmostEqual(r.evidence["total"], math.fsum(cl.values()))

    def test_core_light_control_passes(self):
        """Directing 11-07: S + O + C = 0.12 is inside the range and validates."""
        b = vd.validate(mars_doc(core_light={"S": 0.08, "O": 0.03, "C": 0.01}), "x", mats())
        self.assertIsInstance(b, vd.bd.Body, getattr(b, "text", ""))

    def test_mutant_without_the_core_light_check(self):
        """The record's light-sum rule runs first (in _record_core, before `core_mass = f·Fe/x_Fe` and before the O
        balance). With it removed (the negative check and alloy_mix.mole_fractions replaced by zeros; Mars to the
        record, D2), 1.0 divides by zero (x_Fe = 0) and 1.1 surfaces as bulk_oxygen_excess (a negative core mass
        corrupts the draw): the rule is the only guard, and it names the fault before either."""
        src = Path(pt.__file__).read_text()
        old = ("        if any(v < 0.0 for v in x.values()):\n            raise ValueError(\"negative\")\n"
               "        mol = am.mole_fractions(alloy, x)")
        self.assertEqual(src.count(old), 1)
        mod = types.ModuleType("partition_mutant")
        mod.__file__ = pt.__file__
        import sys
        sys.modules["partition_mutant"] = mod
        try:
            exec(compile(src.replace(old, "        mol = tuple(0.0 for _ in alloy.rows)"), "partition_mutant", "exec"),
                 mod.__dict__)
        finally:
            del sys.modules["partition_mutant"]
        d = mars_doc(core_light={"S": 0.6, "O": 0.3, "C": 0.1})
        with self.assertRaises(ZeroDivisionError):
            mod.partition(d["bulk"], d["bulk"]["params"])
        d = mars_doc(core_light={"S": 0.6, "O": 0.3, "C": 0.2})
        self.assertEqual(mod.partition(d["bulk"], d["bulk"]["params"]).id, "input.bulk_oxygen_excess")

    def test_no_cfmasna_left_refuses(self):
        """Division audit (68 B1 on 9c4ea96b; directing 11-07): a bulk the core leaves with none of the CFMASNa six
        refuses input.bulk_no_mantle before any division. Planted: pure Fe and Fe + H (68's two), and Fe + S, all at
        fe_metal_fraction 1."""
        for el in ({"Fe": 1.0}, {"Fe": 0.3, "H": 0.7}, {"Fe": 0.97, "S": 0.03}):
            with self.subTest(elements=el):
                d = earth_doc()
                d["bulk"]["elements"] = dict(el)
                d["bulk"]["params"] = {"fe_metal_fraction": 1.0}
                r = refused(self, vd.validate(d, "x", mats()), "input.bulk_no_mantle")
                self.assertEqual(sorted(r.evidence["missing"]), sorted(ma.CFMASNA))
        d = earth_doc()
        d["bulk"]["elements"] = {"Fe": 0.97, "S": 0.03}
        d["bulk"]["params"] = {"fe_metal_fraction": 1.0}
        src = Path(pt.__file__).read_text()                  # mutant: the guard removed → the division by zero
        old = "    if not six > 0.0:"
        self.assertEqual(src.count(old), 1)
        mod = types.ModuleType("partition_mutant2")
        mod.__file__ = pt.__file__
        import sys
        sys.modules["partition_mutant2"] = mod
        try:
            exec(compile(src.replace(old, "    if False:"), "partition_mutant2", "exec"), mod.__dict__)
        finally:
            del sys.modules["partition_mutant2"]
        with self.assertRaises(ZeroDivisionError):
            mod.partition({k: d["bulk"][k] for k in ("elements", "source", "source_kind", "grade",
                                                      "counter_evidence_searched")}, d["bulk"]["params"])

    def test_volatile_layer_is_an_ocean(self):
        """Bulk water N1: the document that refused input.bulk_volatile_layer gives the ocean layer, at the ledger's h."""
        self.assertNotIn("input.bulk_volatile_layer", rf.REGISTRY)
        d = earth_doc(potential_temperature=1600.0, surface_temperature_k=300.0)
        el = d["bulk"]["elements"]
        el["H2O"] = 0.01
        s = math.fsum(pt._val(v) for v in el.values())
        d["bulk"]["elements"] = {k: ({"value": v["value"] / s, "sigma": v["sigma"] / s} if isinstance(v, dict) else v / s)
                                 for k, v in el.items()}
        b = vd.validate(d, "x", mats())
        self.assertEqual([l.id for l in b.layers], ["core", "mantle", "lithosphere", "ocean"], getattr(b, "text", ""))   # solved radius
        keys = ("elements", "source", "source_kind", "grade", "counter_evidence_searched")
        h = pt.partition({k: d["bulk"][k] for k in keys}, {}).ledger["volatile"]
        self.assertGreater(h, 0.0)
        self.assertEqual((b.layers[-1].role, b.layers[-1].material, b.layers[-1].extent.value), ("ocean", "h2o", h))

    def test_switch_off_refuses_at_solve_entry(self):
        """§2.4: a bulk_plan mantle solved with silicate_records off refuses before any solve. Control: with it on,
        the same body reaches `_solve` (stubbed here, so nothing is integrated)."""
        b = vd.validate(mars_doc(), "bulk_mars", mats())
        reached = []
        real = sv._solve
        sv._solve = lambda *a, **k: (reached.append(1), (rs.Refusal("stub", "stub", {}, "stub"), None))[1]
        try:
            out, _ = sv.solve(b, context.Options(silicate_records=False))
            refused(self, out, "input.bulk_needs_silicate_records")
            self.assertEqual(reached, [])
            sv.solve(b, context.Options(silicate_records=True))
            self.assertEqual(reached, [1])
        finally:
            sv._solve = real
        e = fv.load_v1(str(ROOT / "engine" / "bodies" / "earth.yaml"))[0]
        self.assertFalse(any(l.composition is not None and "bulk_plan" in l.composition.extra for l in e.layers))


class CoreLightShape(unittest.TestCase):
    """Mars to the record, follow-up 1 F1 (registration 1733ccad A1, post-freeze note 1): one row per shape of
    `params.core_light` on the Mars (E) doc, whose core is fe_alloy_2a. Absent, None and {} are «no light element» and give
    the {} row's Body; a mapping reads as before; every other shape, falsy ones included, is the named refusal
    input.bulk_core_light_shape, and nothing raises. The rows set params directly: mars_doc's `core_light or {…}` would
    turn {} and None into its S/O/C default (note 1 §3).
    The two digests were computed on the untouched landed tip 22e1c5a4 (sha256 of rs.canonical(Body), BitIdentity's
    form; NearStars-artifacts rewrite/followup-1/note-1/digests_at_f2.py → digests-at-f2.out): F1 moves neither Body."""
    EMPTY_AT_F = "f48b1ac9c705e3200687219b0f7bf2e7bcf9d6ae0314b5d4b96cc2a15d6654b8"
    S013_AT_F = "80a3cbbc834b2af5697b41fc78993d24b1ef3750a6c9cc378105102683625a63"
    MISSING = object()
    NON_MAPPINGS = {"'S'": "S", "[['S', 0.1]]": [["S", 0.1]], "0.1": 0.1, "True": True,     # the registration's four
                    "''": "", "[]": [], "()": (), "0": 0, "False": False}                  # falsy ones (68 H1 on note 1)

    @staticmethod
    def doc_with(v):
        doc = copy.deepcopy(mars_doc())
        p = doc["bulk"]["params"]
        if v is CoreLightShape.MISSING:
            p.pop("core_light")
        else:
            p["core_light"] = v
        return doc

    @staticmethod
    def digest(b):
        return hashlib.sha256(rs.canonical(before_the_lid(b)).encode()).hexdigest()

    def test_empty_shapes_are_one_declaration(self):
        """absent, None (an empty YAML value) and {}: one Body, the {} row's Body at F (68 N2 on 0b13c5c7)."""
        for name, v in (("{}", {}), ("absent", self.MISSING), ("None", None)):
            with self.subTest(core_light=name):
                b = vd.validate(self.doc_with(v), "x", mats())
                self.assertIsInstance(b, vd.bd.Body, getattr(b, "text", ""))
                self.assertEqual(self.digest(b), self.EMPTY_AT_F)

    def test_a_mapping_reads_as_before(self):
        b = vd.validate(self.doc_with({"S": 0.13}), "x", mats())
        self.assertIsInstance(b, vd.bd.Body, getattr(b, "text", ""))
        self.assertEqual(self.digest(b), self.S013_AT_F)

    def test_hp_core_keeps_its_declared_light_elements(self):
        """Board 2-89 W1: the core layer of a body given by elements carries core_light on fe_alloy_hp as it does on 2a."""
        doc = mars_doc()
        doc["bulk"]["params"]["core_material"] = "fe_alloy_hp"
        two, hp = (vd.validate(d, "x", mats()) for d in (mars_doc(), doc))
        self.assertIsInstance(hp, vd.bd.Body, getattr(hp, "text", ""))
        two, hp = two.layers[0], hp.layers[0]
        self.assertEqual((hp.material, hp.system), ("fe_alloy_hp", "iron_alloy"))
        self.assertEqual(rs.plain(hp.composition), rs.plain(two.composition))
        self.assertEqual(dict(hp.composition.value), {"S": 0.130, "O": 0.04, "C": 0.014})

    def test_every_non_mapping_is_the_named_refusal(self):
        for name, v in self.NON_MAPPINGS.items():
            with self.subTest(core_light=name):
                r = refused(self, vd.validate(self.doc_with(v), "x", mats()), "input.bulk_core_light_shape")
                self.assertEqual(dict(r.evidence), {"key": "params.core_light", "got": type(v).__name__})

    def test_the_validate_half_refuses_on_its_own(self):
        """68 N1 on 0b13c5c7: «never raises» by construction, not by partition reading first. _bulk_e_layers, given a
        fe_alloy_2a plan and a non-mapping core_light, raises validate's own _Refuse with the shared read's refusal."""
        doc = self.doc_with({"S": 0.13})
        raw, w = doc["bulk"], "x.bulk"
        plan = pt.partition({k: raw[k] for k in ("elements",) + vd.TRIO + ("source_kind",) if k in raw}, raw["params"], w)
        self.assertIsInstance(plan, pt.LayerPlan, getattr(plan, "text", ""))
        self.assertEqual({l["role"]: l["material"] for l in plan.layers}["core"], "fe_alloy_2a")
        params = {**raw["params"], "core_light": "S"}
        with self.assertRaises(vd._Refuse) as cm:
            vd._bulk_e_layers(raw, params, plan, {}, w)
        r = cm.exception.refusal
        self.assertEqual((r.id, r.where, dict(r.evidence)),
                         ("input.bulk_core_light_shape", w, {"key": "params.core_light", "got": "str"}))


class CoreLightNotAlloy(unittest.TestCase):
    """core_light refuse (registration 71a1e719, owner 12-12 (나)): a declared core_light on a non-alloy core is
    refused by name; absent, None and {} still mean «not declared»; malformed values now reach the shape refusal on
    every core material; the alloy test reads the registry record, not a name."""

    def doc(self, **params):
        d = earth_doc()
        d["bulk"]["params"] = dict(params)
        return d

    def test_k1_refused_on_fe_prem(self):
        r = refused(self, vd.validate(self.doc(core_material="fe_prem", core_light={"S": 0.1}), "x", mats()),
                    "input.bulk_core_light_not_alloy")
        self.assertEqual((r.evidence["material"], r.evidence["key"]), ("fe_prem", "params.core_light"))

    def test_k1_not_declared_answers_as_today(self):
        base = vd.validate(earth_doc(), "x", mats())
        self.assertIsInstance(base, vd.bd.Body, getattr(base, "text", ""))
        for cl in ("absent", None, {}):
            with self.subTest(core_light=cl):
                p = {"core_material": "fe_prem"} if cl == "absent" else {"core_material": "fe_prem", "core_light": cl}
                got = vd.validate(self.doc(**p), "x", mats())
                self.assertIsInstance(got, vd.bd.Body, getattr(got, "text", ""))
                self.assertEqual(rs.plain(got), rs.plain(vd.validate(self.doc(core_material="fe_prem"), "x", mats())))

    def test_k1_malformed_now_reaches_the_shape_refusal_on_fe_prem(self):
        for cl in ([], "", 0):
            with self.subTest(core_light=cl):
                refused(self, vd.validate(self.doc(core_material="fe_prem", core_light=cl), "x", mats()),
                        "input.bulk_core_light_shape")

    def test_k1_order(self):
        refused(self, vd.validate(self.doc(core_material="fe_nope", core_light={"S": 0.1}), "x", mats()),
                "input.not_in_vocabulary")
        refused(self, vd.validate(self.doc(core_material="fe_prem", core_light=[]), "x", mats()),
                "input.bulk_core_light_shape")
        d = self.doc(core_material="fe_prem", core_light={"S": 0.1})
        del d["bulk"]["elements"]["Fe"]
        refused(self, vd.validate(d, "x", mats()), "input.missing_key")

    def test_k3_the_record_decides(self):
        from solver import material_registry as mr
        from solver.from_v1 import thaw
        prem = thaw(mr.load(only=["fe_prem"]).get("fe_prem"))
        two_a = thaw(mr.load(only=["fe_alloy_2a"]).get("fe_alloy_2a"))
        self.assertFalse(pt._is_alloy_record("fe_prem", "x", types.SimpleNamespace(get=lambda m: prem)))
        self.assertTrue(pt._is_alloy_record("fe_alloy_2a", "x", types.SimpleNamespace(get=lambda m: two_a)))
        hp_planted = copy.deepcopy(prem)
        hp_planted["phases"][0]["eos"]["alloy_hp"] = {}
        self.assertTrue(pt._is_alloy_record("fe_prem", "x", types.SimpleNamespace(get=lambda m: hp_planted)))
        stripped = copy.deepcopy(two_a)
        for ph in stripped["phases"]:
            ph["eos"].pop("alloy_mix", None)
            ph["eos"].pop("alloy_hp", None)
        self.assertFalse(pt._is_alloy_record("fe_alloy_2a", "x", types.SimpleNamespace(get=lambda m: stripped)))

    def test_registry_loadstop_is_a_named_refusal(self):
        """55 n2 on the core_light clear: a registry LoadStop on the bulk path is input.material_registry, not a crash."""
        from solver import material_registry as mr
        stop = mr.LoadStop("material.kind_rule", types.MappingProxyType({"file": "x.yaml", "why": "planted"}))
        with self.assertRaises(pt._Refuse) as cm:
            pt._is_alloy_record("fe_prem", "x", stop)
        r = cm.exception.refusal
        self.assertEqual(r.id, "input.material_registry")
        self.assertEqual(r.evidence["load_stop"], "material.kind_rule")


if __name__ == "__main__":
    unittest.main(verbosity=2)
