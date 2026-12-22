# 철 합금 기록 시험 — 전사·옛 상과의 비트 일치·새 행(H, Ni)·이름 붙은 거절·키 순서 무관·대조 변이 (철 합금 기록 등록 A1, A2, A5, A6, A6 b, A7)
"""Iron-alloy record registration (artifacts rewrite/alloy-record-prereg.frozen.md, with post-freeze notes 1 and 2):
A1 transcription, A2 phase parity with eos.huang_core_phase (== on every quantity, no tolerance), A5 the new rows and
the frame, A6 the refusals by name, A6 b key order, and the in-suite controls of A7 (the summation-order mutant, (b) and
(c)). Every test reads the record through the registry (`only`: the full load waits for the rebuilt fall sets, note 2 §1).

Run from the worktree root:  python3 -m unittest solver/tests/test_alloy_mix.py
"""
import copy
import dataclasses
import json
import math
import types
import unittest

from solver import alloy_mix as am
from solver import legacy_materials as lm
from solver import material_checks as mc
from solver import material_registry as mr
from solver import material_view as mv
from solver import result
from solver import solve as sv
from solver import validate as vd
from solver.from_v1 import thaw
from solver.tests.test_validate import BASE, refused

eos = lm.eos
interior = lm.interior
REC = thaw(mr.load(only=["fe_alloy_2a"]).get("fe_alloy_2a"))
AL = am.alloy_of(REC)
TRIO = {"grade": "analog", "source": "s", "counter_evidence_searched": "c"}
#: the registration §3 A2 grid: P over [0, 51] GPa with 19, 35 and both one-sided limits; T on the path (0) and off it
P_GRID = sorted({0.0, 1e5, 5e9, 10e9, 15e9, math.nextafter(19e9, 0.0), 19e9, math.nextafter(19e9, math.inf), 23e9, 27e9,
                 31e9, math.nextafter(35e9, 0.0), 35e9, math.nextafter(35e9, math.inf), 40e9, 45e9, 50e9, 51e9})
T_GRID = (0.0, 1700.0, 2100.0, 2300.0, 2400.0, 3000.0)
OC_PAIRS = ((0.04, 0.014), (0.01, 0.005), (0.0, 0.0))
S_WT = tuple(round(0.10 + 0.005 * i, 3) for i in range(31))
C_S_BINARY = tuple(round(0.01 * i, 2) for i in range(31))


def _counters():
    return (dict(eos.DENSITY_REACH), dict(eos.DENSITY_BELOW_REF))


def _reads(ph, p, t):
    """Every quantity A2 names, with the counters each call moves; an exception's type and text stand for a refusal."""
    out = []
    for name, f in (("ln_rho", lambda: ph.ln_rho(p, t)), ("density", lambda: ph.density(p, t)),
                    ("k_t", lambda: ph.k_t_at(p, t)), ("alpha", lambda: ph.alpha_at(p)),
                    ("dpdt_v", lambda: ph.dpdt_v(t, 0.0, p)), ("c_v", lambda: ph.c_v_at(p, t)),
                    ("gamma", lambda: ph.gruneisen(ph.density(p, t), t, 0.0, p)),
                    ("reach", lambda: ph.density_reach(p)), ("below", lambda: ph.note_below_ref(p))):
        before = _counters()
        try:
            v = f()
        except Exception as e:                       # noqa: BLE001 — the refusal is compared, type and text
            v = (type(e).__name__, str(e))
        out.append((name, v, before, _counters()))
    return out


def _reset():
    eos.DENSITY_REACH.update(graded=0, beyond_measured=0)
    eos.DENSITY_BELOW_REF.update(lowest_pa=None, min_p_over_ref=None)


def parity_misses(alloy, limit=None):
    """A2 over the grid: (composition, P, T, quantity) where the record's phase and the legacy phase differ (`!=`)."""
    misses = []
    cases = [({"S": s, "O": o, "C": c}, None) for s in S_WT for o, c in OC_PAIRS]
    cases += [(None, c) for c in C_S_BINARY]
    for w, c_s in cases:
        if w is not None:
            xl = eos.core_mole_fractions(w)
            xr = am.mole_fractions(alloy, w)
        else:
            xl = {"S": c_s, "O": 0.0, "C": 0.0}
            xr = (c_s,) + (0.0,) * (len(alloy.rows) - 1)
        if w is not None and (xl["S"], xl["O"], xl["C"]) != xr[:3]:
            misses.append((w, None, None, "mole fractions"))
            continue
        L, R = eos.huang_core_phase(xl), am.phase(alloy, xr)
        for f in ("name", "rho0", "k0", "k0p", "p_min", "p_max", "p_ref", "alpha_k", "t_ref", "c_v_ref",
                  "p_graded_above", "ref", "join", "join_note", "ceiling_why"):
            if getattr(L, f) != getattr(R, f):
                misses.append((w or c_s, None, None, f))
        for p in P_GRID:
            for t in T_GRID:
                _reset()
                a = _reads(L, p, t)
                _reset()
                b = _reads(R, p, t)
                for (n, va, ba, aa), (_n, vb, bb, ab) in zip(a, b):
                    if (va, ba, aa) != (vb, bb, ab):
                        misses.append((w or c_s, p, t, n))
                if limit and len(misses) >= limit:
                    return misses
    _reset()
    return misses



def _engine_core(s):
    """The old engine's own liquid Fe–S–O–C core at S = s (interior._sulphur_core at the box_ceiling O 0.04, C 0.014):
    the legacy reference these parity tests read since legacy_materials.build_fe_core_light, which built the same
    material bit for bit (test_s10 Builders until then), retired with fe_core_light (Mars to the record, item 4, D3)."""
    with lm.interior._sulphur_core(s, "box_ceiling"):
        return lm.interior.MATERIALS[lm.interior.COMPOSITIONS["earth_like"][3]]

class A1Transcription(unittest.TestCase):
    """A1: the record equals today's eos constants float for float (==), and its texts word for word."""

    def test_end_member_and_frame(self):
        for i, tag in enumerate(("19GPa", "35GPa")):
            p, t, rho, k = eos.HUANG_FE_ANCHORS[tag]
            al, cv, g = eos.HUANG_FE_THERMAL[tag]
            self.assertEqual((AL.p[i], AL.t[i], AL.rho[i], AL.k_t[i]), (p, t, rho * 1e3, k * eos.GPA), tag)
            self.assertEqual((AL.alpha[i], AL.c_v[i], AL.gamma[i]), (al, cv, g), tag)
        self.assertEqual((AL.p_floor, AL.p_graded_above, AL.p_ceiling, AL.k0p),
                         (eos.HUANG_P_FLOOR, eos.HUANG_FE_ANCHORS["35GPa"][0], eos.HUANG_P_CEILING, 4.0))

    def test_rows_s_o_c(self):
        rows = {r.element: r for r in AL.rows}
        self.assertEqual(AL.elements, ("S", "O", "C", "H", "Ni"))                    # the summation order (§1.1 item 5)
        self.assertEqual(rows["S"].drho, (eos.HUANG_S_DRHO["19GPa"], eos.HUANG_S_DRHO["35GPa"]))
        self.assertEqual(rows["S"].dkt, (eos.HUANG_S_DKT["19GPa"], eos.HUANG_S_DKT["35GPa"]))
        for el in ("O", "C"):
            self.assertEqual(rows[el].drho, ((eos.HUANG_X_DRHO["19GPa"][el],), (eos.HUANG_X_DRHO["35GPa"][el],)), el)
            self.assertEqual(rows[el].dkt, ((eos.HUANG_X_DKT["19GPa"][el],), (eos.HUANG_X_DKT["35GPa"][el],)), el)
        for el in ("S", "O", "C"):
            self.assertEqual(rows[el].molar_mass, eos.CORE_MOLAR_MASS[el], el)
        self.assertEqual(AL.fe_molar_mass, eos.CORE_MOLAR_MASS["Fe"])
        self.assertEqual(rows["S"].c_max, eos.HUANG_C_S_SAMPLED)
        self.assertEqual(rows["S"].beyond, eos.HUANG_C_S_REASON)

    def test_texts(self):
        legacy = eos.huang_core_phase({"S": 0.1})
        self.assertEqual((AL.text("ref"), AL.text("join"), AL.text("join_note"), AL.text("ceiling_why")),
                         (legacy.ref, legacy.join, legacy.join_note, legacy.ceiling_why))
        self.assertEqual((AL.text("graded_reason"), AL.text("under_reason"), AL.text("floor_source"),
                          AL.text("over_reason")),
                         (eos.HUANG_GRADED_REASON, eos.FE_S_FIT_FLOOR_REASON, eos.FE_S_FIT_FLOOR_SOURCE,
                          eos.HUANG_CEILING_REASON))
        self.assertEqual(AL.text("gap_reason"), _engine_core(0.14).gap_reason)
        gap = {"S": 0.0, "O": 2.0, "C": 0.0}                       # a bracket ≤ 0: both phases' PhaseGap texts
        with self.assertRaises(eos.PhaseGap) as a:
            eos.huang_core_phase(gap).density(27e9, 0.0)
        with self.assertRaises(eos.PhaseGap) as b:
            am.phase(AL, (0.0, 2.0, 0.0, 0.0, 0.0)).density(27e9, 0.0)
        self.assertEqual(str(a.exception), str(b.exception))

    def test_every_constant_carries_its_printed_value(self):
        """Each constant with a `printed` number equals it after its stated conversion (×1e9 where it says so)."""
        seen = 0
        for path, c in _constants(REC):
            if "printed" not in c:
                continue
            nums = [float(x.replace("−", "-").replace(",", "")) for x in
                    __import__("re").findall(r"[−-]?\d[\d,]*\.?\d*(?:[Ee][−+-]?\d+)?", c["printed"])]
            want = c["value"] / (1e9 if "×1e9" in c.get("conversion", "") else 1.0)
            if c["printed"].count("·cX"):                      # Table S5's «a·cX b»: a is the first number, b the last
                nums = nums[:1] if c.get("note", "").startswith("the coefficient") else nums[-1:]
            self.assertIn(want, nums, f"{path}: {c['printed']} vs {c['value']}")
            seen += 1
        self.assertGreater(seen, 40)

    def test_formula_check_and_registry_rules(self):
        """A8's registry checks on the record: it loads clean (`only`), and its formula check passes."""
        self.assertIsInstance(mr.load(only=["fe_alloy_2a"]), mr.Registry)
        rows = mc.run_formula_checks(REC)
        self.assertTrue(rows and all(r.get("passed") for r in rows), rows)


def _constants(x, path="record"):
    if isinstance(x, dict):
        if "value" in x and "unit" in x and "source" in x:
            yield path, x
            return
        for k, v in x.items():
            yield from _constants(v, f"{path}.{k}")
    elif isinstance(x, list):
        for i, v in enumerate(x):
            yield from _constants(v, f"{path}[{i}]")


class A2Parity(unittest.TestCase):
    """A2: the record's phase equals eos.huang_core_phase(core_mole_fractions(…)) bit for bit on the grid."""

    def test_grid(self):
        misses = parity_misses(AL)
        self.assertEqual(misses, [], misses[:5])

    def test_grid_inside_every_non_s_rows_box(self):
        """[D] parity is claimed where every non-S row is inside its c_max: the largest x_O and x_C on the grid."""
        xo = max(am.mole_fractions(AL, {"S": s, "O": o, "C": c})[1] for s in S_WT for o, c in OC_PAIRS)
        xc = max(am.mole_fractions(AL, {"S": s, "O": o, "C": c})[2] for s in S_WT for o, c in OC_PAIRS)
        print(f"  [D] grid max x_O {xo:.4f}, x_C {xc:.4f} (row c_max 0.148)")
        self.assertLess(xo, 0.148)
        self.assertLess(xc, 0.148)

    def test_material_refusals(self):
        """The Material's floor and ceiling refusals and its density, against the engine's own core (A2's refusal texts)."""
        for s in (0.12, 0.1473127111806394, 0.2):
            L = _engine_core(s)
            R = am.material(AL, {"S": s, "O": 0.04, "C": 0.014})
            for p in (-1e9, 0.0, 20e9, 51e9, math.nextafter(51e9, math.inf), 51.5e9, 60e9):
                for t in (0.0, 2300.0):
                    got = []
                    for m in (L, R):
                        try:
                            got.append(m.density(p, t))
                        except Exception as e:             # noqa: BLE001
                            got.append((type(e).__name__, str(e).replace(m.name, "<name>")))
                    self.assertEqual(got[0], got[1], (s, p, t))


class A5NewRows(unittest.TestCase):
    """A5: H and Ni answer by the rule's closed form, past c_max they grade, the ceiling refuses, below 19 GPa counts."""

    def _x(self, el, c):
        return tuple(c if r.element == el else 0.0 for r in AL.rows)

    def test_closed_form(self):
        rows = {r.element: r for r in AL.rows}
        for el in ("H", "Ni"):
            b19, b35 = rows[el].drho[0][0], rows[el].drho[1][0]
            for c in (0.074, 0.148):
                ph = am.phase(AL, self._x(el, c))
                for p in (19e9, 27e9, 35e9):
                    b = b19 + (b35 - b19) / 16e9 * (p - 19e9)            # the column, P-linear through the anchors
                    rho_path = math.exp(eos.huang_fe_path(p)[0])          # the legacy pure-Fe path, independent code
                    want = rho_path + b * c * 1e3                         # on the path: ρ_path·(1 + Δρ/ρ_path)
                    got = ph.density(p, 0.0)
                    self.assertLess(abs(got / want - 1.0), 1e-12, (el, c, p, got, want))

    def test_grades_past_c_max(self):
        for el in ("H", "Ni"):
            grade, why = am.phase(AL, self._x(el, 0.20)).density_reach(20e9)
            self.assertEqual(grade, "graded-extrapolation")
            self.assertIn(f"c_{el} 0.2000", why)
            self.assertIn("0.0520", why)                                   # the distance past 0.148
            self.assertIn("표본 끝의 출처", why)
        self.assertEqual(am.phase(AL, self._x("H", 0.10)).density_reach(20e9), ("ok", ""))

    def test_ceiling_refused_with_todays_text(self):
        m = am.material(AL, {"S": 0.10, "O": 0.04, "C": 0.014, "H": 0.002})
        legacy = _engine_core(0.10)
        msgs = []
        for mat in (m, legacy):
            with self.assertRaises(eos.PhaseGap) as e:
                mat.density(51.5e9, 2500.0)
            msgs.append(str(e.exception))
        self.assertEqual(msgs[0], msgs[1])

    def test_below_19_gpa_counted(self):
        _reset()
        am.phase(AL, self._x("H", 0.10)).note_below_ref(10e9)
        self.assertEqual(eos.DENSITY_REACH["beyond_measured"], 1)
        self.assertEqual(eos.DENSITY_BELOW_REF["lowest_pa"], 10e9)
        _reset()


def _native(comp, material="fe_alloy_2a", closure=None):
    d = copy.deepcopy(BASE)
    d["inputs"]["mass_earth"] = 0.107                       # Mars-sized: an Earth-mass core passes the 51 GPa ceiling
    d["layers"][0].update(material=material, system="iron_alloy", composition={"value": dict(comp), **TRIO})
    if closure is not None:
        d["closure"] = closure
    return d


class GuardsKilled(unittest.TestCase):
    """68 H2: a killing test for every new guard (mutants after an identity copy: code note 2)."""

    def _stop(self, f):
        rec = copy.deepcopy(REC)
        f(rec, rec["phases"][0]["eos"]["alloy_mix"])
        return mr.check_record(rec, "fe_alloy_2a.yaml", mr.read_manifest(mr.MATERIALS_DIR / "sources.yaml"))

    def _kind_rule(self, f, phrase):
        got = self._stop(f)
        self.assertIsInstance(got, mr.LoadStop, phrase)
        self.assertEqual(got.id, "material.kind_rule", got)
        self.assertIn(phrase, got.evidence["why"])

    def test_identity_loads(self):
        self.assertNotIsInstance(self._stop(lambda rec, am_: None), mr.LoadStop)

    def test_k1_single_liquid(self):
        def solid(rec, am_):
            rec["phases"][0]["state"] = "solid"
        self._kind_rule(solid, "single record's liquid phase")

    def test_k1_two_distinct_rising_anchors(self):
        def same_tag(rec, am_):
            am_["anchors"][1]["tag"] = am_["anchors"][0]["tag"]
        def falling(rec, am_):
            am_["anchors"][0]["p"]["value"], am_["anchors"][1]["p"]["value"] = 35e9, 19e9
        self._kind_rule(same_tag, "two anchors with distinct tags")
        self._kind_rule(falling, "two anchors with distinct tags")

    def test_n1_no_row_named_fe(self):
        """r2 n1 on eb637696 (Mars to the record, item 6): Fe is the remainder, never a row (C4)."""
        def fe_row(rec, am_):
            r = copy.deepcopy(am_["rows"][-1])
            r["element"] = "Fe"
            am_["rows"].append(r)
        self._kind_rule(fe_row, "no row named Fe")

    def test_n1_rows_inside_the_schema_list(self):
        """r2 n1: every row's element is in the record schema's alloy_mix_elements list (C4)."""
        # the plant is an element in no list: Si joined alloy_mix_elements with fe_alloy_hp (1b85b2fc, registration
        # §5.1), so an Si row no longer lies outside it; «Si only in hp» is test_fsi2a_si_row_needs_alloy_hp
        def mg_row(rec, am_):
            r = copy.deepcopy(am_["rows"][-1])
            r["element"] = "Mg"
            am_["rows"].append(r)
        self._kind_rule(mg_row, "outside the record schema's list")

    def test_fsi2a_si_row_needs_alloy_hp(self):
        """F-si-2a (registration frozen 0ec5f152, item 3a): an Si row in a record without alloy_hp is refused at load;
        before the rule it loaded and solved on the planted coefficients."""
        def si_row(rec, am_):
            r = copy.deepcopy(am_["rows"][-1])
            r["element"] = "Si"
            am_["rows"].append(r)
        self._kind_rule(si_row, "need an alloy_hp block")

    def test_fsi2a_hp_record_with_si_loads(self):
        """F-si-2a item 3b: the shipped fe_alloy_hp, whose Si row sits beside its alloy_hp block, loads through
        check_record (test_alloy_hp's KindRule calls _alloy_hp_rule directly, not the record check)."""
        hp = thaw(mr.load(only=["fe_alloy_hp"]).get("fe_alloy_hp"))
        self.assertIn("Si", [r["element"] for r in hp["phases"][0]["eos"]["alloy_mix"]["rows"]])
        got = mr.check_record(hp, "fe_alloy_hp.yaml", mr.read_manifest(mr.MATERIALS_DIR / "sources.yaml"))
        self.assertNotIsInstance(got, mr.LoadStop, got)

    def test_fsi2a_schema_lists_helper(self):
        """F-si-2a A6: the schema helper's three named Stops on a patched mapping, by id and text."""
        base = {"alloy_mix_elements": ["S", "O", "C", "H", "Ni", "Si"], "alloy_mix_hp_elements": ["Si"]}
        self.assertEqual(mr._alloy_element_lists(base), (base["alloy_mix_elements"], ["Si"]))
        for patch, phrase in (({"alloy_mix_hp_elements": ["Mg"]}, "must be a subset of alloy_mix_elements: ['Mg']"),
                              ({"alloy_mix_hp_elements": None}, "schema lacks alloy_mix_hp_elements"),
                              ({"alloy_mix_elements": None}, "schema lacks alloy_mix_elements")):
            sch = {k: v for k, v in {**base, **patch}.items() if v is not None}
            with self.assertRaises(mr._Stop) as cm:
                mr._alloy_element_lists(sch)
            self.assertEqual(cm.exception.stop.id, "material.kind_rule")
            self.assertIn(phrase, cm.exception.stop.evidence["why"])

    def test_n1_schema_list_equals_the_body_schema_components(self):
        """r2 n1: the two lists cannot drift — solver/materials/schema.yaml's alloy_mix_elements equals
        solver/data/schema.yaml's iron_alloy components (C4's control: the list without Ni is RED, shown in the code
        note's mutant table)."""
        from solver import validate as vd_
        self.assertEqual(list(mr.SCHEMA["alloy_mix_elements"]),
                         list(vd_.SCHEMA["composition_systems"]["iron_alloy"]["components"]))

    def test_n1_first_row_is_the_quadratic_s_row(self):
        """r2 n1: A2/A3 parity starts the Δρ total on the S row, so the first row is S and quadratic (C4)."""
        def s_second(rec, am_):
            am_["rows"][0], am_["rows"][1] = am_["rows"][1], am_["rows"][0]
        def s_constant(rec, am_):
            s = am_["rows"][0]
            s["kind"] = "constant"
            for blk in ("drho", "dkt"):
                for c in s[blk]:
                    c.pop("a", None)
        self._kind_rule(s_second, "first row is the quadratic S row")
        self._kind_rule(s_constant, "first row is the quadratic S row")

    def test_k1_frame_holds_the_anchors(self):
        def low(rec, am_):
            am_["frame"]["p_graded_above"]["value"] = 30e9
        def ceiling_low(rec, am_):
            am_["frame"]["p_ceiling"]["value"] = 34e9
        self._kind_rule(low, "frame must hold the anchors")
        self._kind_rule(ceiling_low, "frame must hold the anchors")

    def test_k1_distinct_elements(self):
        def twice(rec, am_):
            am_["rows"][3]["element"] = "O"
        self._kind_rule(twice, "rows repeat an element")

    def test_k1_column_tags(self):
        def swapped(rec, am_):
            am_["rows"][1]["drho"][0]["anchor"], am_["rows"][1]["drho"][1]["anchor"] = "35GPa", "19GPa"
        self._kind_rule(swapped, "one column per anchor")

    def test_k1_a_presence(self):
        def s_without_a(rec, am_):
            del am_["rows"][0]["dkt"][1]["a"]
        def o_with_a(rec, am_):
            am_["rows"][1]["drho"][0]["a"] = copy.deepcopy(am_["rows"][1]["drho"][0]["b"])
        self._kind_rule(s_without_a, "`a` on every column")
        self._kind_rule(o_with_a, "`a` on every column")

    def test_k2_block_and_form_together(self):
        def no_block(rec, am_):
            del rec["phases"][0]["eos"]["alloy_mix"]
        self._kind_rule(no_block, "the alloy_mix block belongs to an alloy_mix-form phase")

    def _alloy(self, comp, params=None, closure=("R", None, None), x=None):
        lay = types.SimpleNamespace(id="core", params=params or {},
                                    composition=None if comp is None else types.SimpleNamespace(value=comp))
        body = types.SimpleNamespace(closure=types.SimpleNamespace(kind=closure[0], name=closure[1], layer=closure[2]),
                                     surface=types.SimpleNamespace(t_pot=1600.0), layers=(lay,))
        on_me = closure[0] == "composition" and closure[2] == "core"
        return sv._alloy_view(body, lay, on_me, 0.0, "fe_alloy_2a", REC, x)

    def test_v_identity_builds(self):
        view, why = self._alloy({"S": 0.15, "O": 0.04, "C": 0.014})
        self.assertIsNone(why)
        view, why = self._alloy({"S": "fit", "O": 0.04, "C": 0.014}, closure=("composition", "S", "core"), x=0.15)
        self.assertIsNone(why)

    def test_v1_record_params(self):
        self.assertEqual(self._alloy({"S": 0.15}, params={"density": 1.0})[1][0], "record_params")

    def test_v2_marker_not_on_the_closure(self):
        self.assertEqual(self._alloy({"S": "fit", "O": 0.04})[1][0], "record_composition")

    def test_v3_no_composition(self):
        self.assertEqual(self._alloy(None)[1][0], "record_composition")

    def test_r1_the_shipped_resolver(self):
        """validate's per-record check through LegacyMaterials (not the stub): the record's rows; None for others."""
        res = lm.LegacyMaterials(mr.load(only=["fe_alloy_2a"]))
        self.assertEqual(res.record_components("fe_alloy_2a"), AL.elements)
        self.assertIsNone(res.record_components("fe_core_light"))
        self.assertIsInstance(vd.validate(_native({"S": 0.15, "H": 0.001}), materials=res), vd.bd.Body)
        refused(self, vd.validate(_native({"S": 0.15, "Si": 0.01}), materials=res), "input.composition_component",
                component="Si")

    def test_fe_is_never_a_declared_component(self):
        with self.assertRaises(ValueError):
            am.mole_fractions(AL, {"S": 0.15, "Fe": 0.8})


class _Res:
    """A resolver that knows the record's components without loading the full registry (which waits for the sets)."""

    def __init__(self, takes=AL.elements):
        self.takes = takes

    def known(self, material_id):
        return True

    def composition_window(self, material_id, system):
        return None

    def pressure_floor(self, material_id):
        return 0.0

    def record_components(self, material_id):
        return self.takes if material_id == "fe_alloy_2a" else None


class A6Refusals(unittest.TestCase):
    def _view(self, body):
        layer = body.layers[0]
        on_me = body.closure.kind == "composition" and body.closure.layer == layer.id
        return sv._view_for(body, layer, 0.15 if on_me else None, 0.0, registry=mr.load(only=["fe_alloy_2a"]))

    def test_h_or_ni_on_fe_core_light(self):
        """Refused at load (68 H1: as at 30e68825, input.composition_component; a name no resolver lists takes
        IRON_ALLOY_BASE). Mars to the record, item 4 (D3): the builder's second line is retired with fe_core_light, so
        a Body that skipped validate and names it gets no view at all, H or not (composition_not_consumed: nothing
        builds that name any more). The H refusal this test held on the builder is gone with the builder."""
        for el in ("H", "Ni"):
            refused(self, vd.validate(_native({"S": 0.15, "O": 0.04, "C": 0.014, el: 0.001}, "fe_core_light"),
                                      materials=_Res()), "input.composition_component", component=el)
            ok = vd.validate(_native({"S": 0.15, "O": 0.04, "C": 0.014}, "fe_core_light"), materials=_Res())
            for extra in ({}, {el: 0.001}):
                core = ok.layers[0]
                core = dataclasses.replace(core, composition=dataclasses.replace(
                    core.composition, value={**dict(core.composition.value), **extra}))
                body = dataclasses.replace(ok, layers=(core,) + ok.layers[1:])
                view, why = self._view(body)
                self.assertIsNone(view)
                self.assertEqual(why[0], "composition_not_consumed")

    def test_h_and_ni_per_material(self):
        """68 H1: every material that takes an iron_alloy composition, with H and Ni. fe_core_light and any other
        material refuse them at load (IRON_ALLOY_BASE); the alloy_mix record takes them (its rows)."""
        for mat in ("fe_core_light", "fe_prem"):
            for el in ("H", "Ni"):
                refused(self, vd.validate(_native({"S": 0.15, el: 0.001}, mat), materials=_Res()),
                        "input.composition_component", component=el)
        for el in ("H", "Ni"):
            self.assertIsInstance(vd.validate(_native({"S": 0.15, el: 0.001}), materials=_Res()), vd.bd.Body)
        refused(self, vd.validate(_native({"S": 0.15, "H": 0.001})), "input.composition_component", component="H")

    def test_component_the_record_does_not_take(self):
        out = vd.validate(_native({"S": 0.15, "H": 0.001}), materials=_Res(takes=("S", "O", "C")))
        refused(self, out, "input.composition_component", component="H")

    def test_component_outside_iron_alloy(self):
        refused(self, vd.validate(_native({"S": 0.15, "Si": 0.02}), materials=_Res()), "input.composition_component",
                component="Si")

    def test_light_sum_at_or_above_one(self):
        lay = types.SimpleNamespace(id="core", params={}, composition=types.SimpleNamespace(value={"S": 0.6, "O": 0.4}))
        body = types.SimpleNamespace(closure=types.SimpleNamespace(kind="R", name=None, layer=None),
                                     surface=types.SimpleNamespace(t_pot=1600.0), layers=(lay,))
        view, why = sv._alloy_view(body, lay, False, 0.0, "fe_alloy_2a", REC)
        self.assertIsNone(view)
        self.assertEqual(why[0], "record_composition")

    def test_non_s_closure_axis(self):
        lay = types.SimpleNamespace(id="core", params={}, composition=types.SimpleNamespace(value={"S": 0.15, "O": "fit"}))
        body = types.SimpleNamespace(closure=types.SimpleNamespace(kind="composition", name="O", layer="core"),
                                     surface=types.SimpleNamespace(t_pot=1600.0), layers=(lay,))
        view, why = sv._alloy_view(body, lay, True, 0.0, "fe_alloy_2a", REC, 0.04)
        self.assertIsNone(view)
        self.assertEqual(why[0], "closure_axis")

    def test_v1_h_still_refused(self):
        """Frozen A6: a v1 body with H in core_light_elements is refused at load, as at 30e68825. Kept and strengthened
        after Mars moved to the record (owner 12-08, Mars note 3, iron-alloy note 6): the v1 row maps to fe_alloy_2a,
        which takes H and Ni, so from_v1 itself refuses any component beyond S, O, C, by name, before validate — for H
        and Ni, on the production load in both switch states and on the conversion; the old engine refuses H by its own
        vocabulary, unchanged."""
        import pathlib
        import tempfile
        from solver import from_v1 as fv, yamlio
        mars = pathlib.Path(__file__).resolve().parents[2] / "engine" / "bodies" / "mars.yaml"
        for el in ("H", "Ni"):
            raw = thaw(yamlio.load_data(str(mars)))
            raw["inputs"]["core_light_elements"]["value"][el] = 0.001
            with self.subTest(element=el, path="from_v1"):
                got = fv.from_v1(raw)
                got = got[0] if isinstance(got, tuple) else got
                refused(self, got, "input.composition_component", layer_id="core", system="iron_alloy", component=el,
                        known=("S", "O", "C"))
            with tempfile.TemporaryDirectory() as t:
                p = pathlib.Path(t) / "mars.yaml"
                p.write_text(mars.read_text(encoding="utf-8").replace("value: {S: fit, O: 0.04, C: 0.014}",
                                                                      f"value: {{S: fit, O: 0.04, C: 0.014, {el}: 0.001}}"),
                             encoding="utf-8")
                for switch in (False, True):
                    with self.subTest(element=el, path="load_v1", silicate_records=switch):
                        got = fv.load_v1(str(p), silicate_records=switch)
                        got = got[0] if isinstance(got, tuple) else got
                        refused(self, got, "input.composition_component", component=el)
        raw = thaw(yamlio.load_data(str(mars)))
        raw["inputs"]["core_light_elements"]["value"]["H"] = 0.001
        got, reason = interior.read_core_light_elements(raw["inputs"]["core_light_elements"])
        self.assertIsNone(got)
        self.assertIn("core_light_elements.H", reason)


def _plain(out):
    return json.dumps(result.plain(out), sort_keys=True, default=repr)


class A6bKeyOrder(unittest.TestCase):
    """A6 b: the same composition in any key order gives == answers on every float and the same solve_id."""

    def test_permutations(self):
        base = {"S": 0.15, "O": 0.04, "C": 0.014, "H": 0.002}
        orders = (("S", "O", "C", "H"), ("O", "S", "C", "H"), ("H", "S", "O", "C"), ("H", "C", "O", "S"))
        outs = []
        for order in orders:
            body = vd.validate(_native({k: base[k] for k in order}), materials=_Res())
            out, _w = sv.solve(body)
            self.assertIsInstance(out, result.Answer, getattr(out, "text", ""))
            outs.append(_plain(out))
        self.assertEqual(len(set(outs)), 1)
        self.assertIn('"solve_id"', outs[0])


class ReadersFoundByA3(unittest.TestCase):
    """The two core readers A3's pre-run found keyed on a material name or view type (iron-alloy record code note)."""

    def test_material_id_follows_the_legacy_naming(self):
        """closure.opposite_walls keys on the refusing view's material id; the legacy core's id carries its S (wt% to 4
        decimals), so the record's must change exactly where the legacy one does."""
        for s1, s2 in ((0.13, 0.25), (0.1473127111806394, 0.1473127111805925), (0.147312, 0.147313)):
            legacy = [_engine_core(s).name for s in (s1, s2)]
            record = [am.material_name(AL, {"S": s, "O": 0.04, "C": 0.014}) for s in (s1, s2)]
            self.assertEqual(legacy[0] == legacy[1], record[0] == record[1], (s1, s2, legacy, record))
        v = mv.alloy_view(REC, {"S": 0.15, "O": 0.04, "C": 0.014}, 1600.0)
        self.assertEqual(v.material_id, v.mat.name)

    def test_crust_note_x0_reads_the_core_s(self):
        """_solve's crust note: the x₀ the core holds, its S on an alloy core too (it was the extent: keyed on the name)."""
        core = types.SimpleNamespace(id="core", material=REC["id"], extent=types.SimpleNamespace(value=1695000.0),
                                     composition=types.SimpleNamespace(value={"S": 0.1473, "O": 0.04, "C": 0.014}))
        mantle = types.SimpleNamespace(id="mantle", params={}, composition=None)
        body = types.SimpleNamespace(layers=(core, mantle), closure=types.SimpleNamespace(layer="mantle"))
        self.assertEqual(sv._held_x0(body, core), 0.1473)
        venus = types.SimpleNamespace(id="core", material="fe_prem", extent=types.SimpleNamespace(value=0.3),
                                      composition=None)
        self.assertEqual(sv._held_x0(types.SimpleNamespace(layers=(venus, mantle), closure=body.closure), venus), 0.3)


class ContextFormReaders(unittest.TestCase):
    """alloy_mix joined mr.CONTEXT_FORMS; every reader that maps a context form must know it (the wired steps at
    11740fa1 found material_p4.CONTEXT_SUITES without it: test_materials_generated, unwired, and the materials CLI's
    `check fe_alloy_2a` both raised KeyError 'alloy_mix')."""

    def test_every_context_form_names_its_suite(self):
        from solver import material_p4 as p4
        self.assertEqual(set(mr.CONTEXT_FORMS) - set(p4.CONTEXT_SUITES), set())

    def test_the_record_is_listed_as_a_context_record(self):
        from solver import material_p4 as p4
        self.assertTrue(p4.is_context_record(REC))
        form = next(ph["eos"]["form"] for ph in REC["phases"] if ph["eos"]["form"] in mr.CONTEXT_FORMS)
        self.assertIn("test_alloy_mix.py", p4.CONTEXT_SUITES[form])


class A7Controls(unittest.TestCase):
    """The in-suite controls of A7: each mutant record must make its acceptance test red."""

    def _mut(self, f):
        rec = copy.deepcopy(REC)
        f(rec["phases"][0]["eos"]["alloy_mix"])
        return am.alloy_of(rec)

    def test_summation_order_mutant_turns_a2_red(self):
        def swap(blk):
            rows = blk["rows"]
            i, j = [r["element"] for r in rows].index("O"), [r["element"] for r in rows].index("C")
            rows[i], rows[j] = rows[j], rows[i]
        self.assertTrue(parity_misses(self._mut(swap), limit=1))

    def test_b_h_sign_flip_turns_a5_red(self):
        def flip(blk):
            h = next(r for r in blk["rows"] if r["element"] == "H")
            h["drho"][0]["b"]["value"] = -h["drho"][0]["b"]["value"]
        al = self._mut(flip)
        x = tuple(0.074 if r.element == "H" else 0.0 for r in al.rows)
        rho_path = math.exp(eos.huang_fe_path(19e9)[0])
        want = rho_path + {r.element: r for r in AL.rows}["H"].drho[0][0] * 0.074 * 1e3
        self.assertGreater(abs(am.phase(al, x).density(19e9, 0.0) / want - 1.0), 1e-12)

    def test_c_s_c_max_turns_a2_red(self):
        def wider(blk):
            next(r for r in blk["rows"] if r["element"] == "S")["c_max"]["value"] = 0.31
        self.assertTrue(parity_misses(self._mut(wider), limit=1))

    def test_identity_copy_is_green(self):
        self.assertEqual(parity_misses(self._mut(lambda blk: None), limit=1), [])


if __name__ == "__main__":
    unittest.main()
