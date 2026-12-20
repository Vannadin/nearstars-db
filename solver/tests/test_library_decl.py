# 2-45 시험: 선언으로 읽는 라이브러리(소금물·고정 축·시험 전용 금지·미분 경로 알림)와 선언으로 잇는 두 자료(세 쌍·거절)
"""Tests of 2-45 (pc/ea-kernel/2-45/registration.frozen.md): the library reader by declaration (§2 (A), acceptance 3,
5(i), 5(iv)–(vi)) and the two-source join by declaration (§2 (B), acceptance 4)."""
import copy
import math
import types
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml

from solver import liquid_join as lj
from solver import material_library as ml
from solver import material_registry as mr
from solver import material_view as mv
from solver import solve as sv
from solver.tests.test_material_library import lib_record, load
from solver.tests.test_material_registry import const

H2O = yaml.safe_load((Path(mr.__file__).parent / "materials" / "h2o.yaml").read_text(encoding="utf-8"))
BY_ID = {ph["id"]: ph for ph in H2O["phases"]}
KEYS = ("rho", "s", "c_p", "alpha", "dtdp")
M1 = {"m": const(1.0, "mol/kg")}


def brine(fixed=M1, submodel="NaCl_aq_LP_2026"):
    rec = lib_record(submodel=submodel)
    lib = rec["phases"][0]["eos"]["library"]
    if fixed is not None:
        lib["fixed"] = copy.deepcopy(fixed)
    return rec


def getprop(name, p, t, m):
    from seafreeze.seafreeze import getProp
    pt = np.empty((1,), dtype=object)
    pt[0] = (p / 1e6, t, m)
    o = getProp(pt, name)
    return {k: float(np.ravel(getattr(o, n))[0]) for k, n in (("rho", "rho"), ("alpha", "alpha"), ("c_p", "Cp"),
                                                               ("k_t", "Kt"))}


class Brine(unittest.TestCase):
    """Acceptance 3: a brine record (NaCl_aq_LP_2026 at m = 1 mol/kg) loads and reads through the solver unchanged.
    The ρ line is also the check of the per-mass basis (55 H5): ρ = 1/(∂G/∂P) of the reduced spline must be getProp's
    solution density."""
    NODES = ((1.0e5, 300.0), (3.0e8, 260.0), (9.0e8, 340.0))

    def test_loads(self):
        reg = load(brine())
        self.assertIsInstance(reg, mr.Registry, getattr(reg, "evidence", None))
        self.assertIn("toy", reg.records)

    def test_reads_equal_the_package(self):
        lib = ml.phase(brine()["phases"][0]["eos"]["library"])
        worst = {}
        for p, t in self.NODES:
            got, want = lib.at(p, t), getprop("NaClaq_LP", p, t, 1.0)
            for k in ("rho", "alpha", "c_p"):
                worst[k] = max(worst.get(k, 0.0), abs(got[k] / want[k] - 1.0))
            worst["k_t"] = max(worst.get("k_t", 0.0), abs(got["k_t"] / (want["k_t"] * 1e6) - 1.0))
        print(f"\n  [2-45 a3] brine vs getProp(NaClaq_LP, m 1), worst relative: {worst}")
        self.assertTrue(all(v < 1e-9 for v in worst.values()), worst)

    def test_the_view_reads_it(self):
        v = mv.RecordView(brine(), 300.0)
        rho, dtdp, _n = v.state(3.0e8, 300.0)
        want = getprop("NaClaq_LP", 3.0e8, 300.0, 1.0)
        self.assertLess(abs(rho / want["rho"] - 1.0), 1e-9)
        self.assertGreater(dtdp, 0.0)

    def test_m0_against_pure_water_printed(self):
        """Not a pass line: at m = 0 the brine fit against SeaFreeze's water1, the size the two fits differ."""
        lib = ml.phase(brine({"m": const(0.0, "mol/kg")})["phases"][0]["eos"]["library"])
        d = max(abs(lib.at(p, t)["rho"] / ml.SeaFreezePhase("water1").at(p, t)["rho"] - 1.0) for p, t in self.NODES)
        print(f"\n  [2-45 a3] m 0 vs water1, worst relative ρ: {d:.2e}")
        self.assertTrue(math.isfinite(d))

    def test_control_revert_reader_refuses(self):
        """5(i): with (A) reverted (the view builds SeaFreezePhase(submodel), no fixed axes), the brine refuses by name."""
        with mock.patch.object(ml, "phase", lambda lib: ml.SeaFreezePhase(lib["submodel"])):
            with self.assertRaises(ValueError) as e:
                mv.RecordView(brine(), 300.0)
        self.assertIn("'m'", str(e.exception))


class Fixed(unittest.TestCase):
    """5(iv): the `fixed` rules (§2 (A)), each refusing with material.library_fixed and naming the axis; a value on a
    knot end loads."""

    def stop(self, rec):
        reg = load(rec)
        self.assertIsInstance(reg, mr.Registry)
        return reg.unavailable.get("toy")

    def test_each_rule(self):
        cases = {
            "below the knots": (brine({"m": const(-0.1, "mol/kg")}), "outside the knots"),
            "above the knots": (brine({"m": const(7.5, "mol/kg")}), "outside the knots"),
            "a key naming no axis": (brine({**M1, "x": const(1.0, "1")}), "names no axis"),
            "fixed on a P–T spline": (brine(M1, submodel="water1"), "P–T spline"),
            "no fixed on a 3-axis spline": (brine(None), "fix it in library.fixed"),
            "another unit": (brine({"m": const(1.0, "mol/L")}), "no conversion"),
        }
        for name, (rec, word) in cases.items():
            with self.subTest(name):
                got = self.stop(rec)
                self.assertIsNotNone(got)
                self.assertEqual(got.id, "material.library_fixed")
                self.assertIn(word, got.evidence["why"])

    def test_on_a_knot_end_loads(self):
        lo, hi = ml._raw_knot_ends("NaCl_aq_LP_2026", 2)
        for v in (lo, hi):
            with self.subTest(v):
                self.assertIsNone(self.stop(brine({"m": const(v, "mol/kg")})))


class TestOnly(unittest.TestCase):
    """5(v), the 10-11 rule as data: a test-only submodel named by a record refuses by name; NaCl_aq_LP_2026 loads."""

    def test_both_sides(self):
        reg = load(lib_record(submodel="VII_X_French"))
        self.assertEqual(reg.unavailable["toy"].id, "material.library_pin")
        self.assertIn("not one a record may name", reg.unavailable["toy"].evidence["why"])
        self.assertIn("toy", load(brine()).records)
        self.assertIn("VII_X_French", ml.TEST_ONLY_SUBMODELS)


class DerivativeNote(unittest.TestCase):
    """5(vi), 55 H1: the derivative-path note fires for a library phase of any adapter, not only SeaFreezePhase."""

    class Planted(ml.LibraryPhase):
        submodel = "planted_x"

        def __init__(self, note):
            self.note = note

        def derivative_note(self):
            return self.note

    def notes(self, lib):
        body = types.SimpleNamespace(layers=[types.SimpleNamespace(id="a")])
        views = {"a": types.SimpleNamespace(phases=[types.SimpleNamespace(library=lib)])}
        return sv.library_derivative_notes(body, views)

    def test_fires_and_control(self):
        got = self.notes(self.Planted(ml.SPLEV_NOTE))
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0].kind, list(got[0].fields["phases"])), ("library_derivative_path", ["planted_x"]))
        self.assertEqual(self.notes(self.Planted(None)), [])


def join(low, high, p, t, t_cold, p_lo, s0=None):
    """A Join of two declared sides (descriptions), powers 4, 240 p nodes from p_lo, 120 t nodes (at 60 and 30 the NaCl pair steps 4.6e-4 in c_P: the edge fit, not the rule); s0 the sides' s
    difference at the corner unless given."""
    lo, hi = lj.source(low), lj.source(high)
    if s0 is None:
        s0 = lo.at(p, t)["s"] - hi.at(p, t)["s"]
    return lj.Join(low, high, p, t, 4.0, 4.0, t_cold, s0, ((p_lo, p, 240),), 120)


def side_state(j, side, p, t):
    o, d = (j.low, j.high)[side].at(p, t), j.shift(p, t)[side]
    v0 = 1.0 / o["rho"]
    v, vt, c_p = v0 + d[1, 0], v0 * o["alpha"] + d[1, 1], o["c_p"] - t * d[0, 2]
    return dict(rho=1.0 / v, s=o["s"] + side * j.s0 - d[0, 1], c_p=c_p, alpha=vt / v, dtdp=vt * t / c_p)


def steps(j, p_lo):
    """The largest relative step between the two sides along the t edge (p_lo..p at t) and the p edge (t_cold..t at p)."""
    worst = 0.0
    for p, t in [(p, j.t) for p in np.linspace(p_lo, j.p, 20)] + [(j.p, t) for t in np.linspace(j.t_cold, j.t, 20)]:
        a, b = side_state(j, 0, p, t), side_state(j, 1, p, t)
        worst = max(worst, *(abs(a[k] / b[k] - 1.0) for k in KEYS))
    return worst


def lib_desc(sub, fixed=None):
    return ("library", "SeaFreeze", sub, None if fixed is None else tuple((a, float(x["value"]), x["unit"])
                                                                          for a, x in fixed.items()))


PAIRS = {   # acceptance 4, with the boxes printed in the registration (55 H4)
    "(i) iapws95 evaluator | water2": (lj.describe(BY_ID["water95"]["eos"]), lib_desc("water2"), 1.0e9, 480.0, 300.0, 1.0e7),
    "(ii) NaCl LP | HP at m 1": (lib_desc("NaCl_aq_LP_2026", M1), lib_desc("NaCl_aq_HP_2026", M1), 1.0e9, 480.0, 300.0,
                                 5.0e8),
    "(iii) Ih | iapws06_ih (two solids)": (lib_desc("Ih"), lj.describe(BY_ID["ih_cold"]["eos"]), 2.0e8, 250.0, 200.0, 1.0e6),
}


class Pairs(unittest.TestCase):
    """Acceptance 4: three declared pairs, none of them SeaFreeze's water1 | water2, each meeting as an L; design note 8's
    edge condition (the two shifted sides agree on both edges) holds to test_liquid_join's line (1e-4 relative), and the
    controls of test_liquid_join (the corner's term left out; the p edge left out) break it."""

    def test_each_pair(self):
        real = lj.Join.shift
        zero = lambda _x, _nu=0: np.zeros(3)                                                       # noqa: E731

        def with_out(drop):
            def shift(j, p, t):
                with mock.patch.dict(j.__dict__, {"_fit": drop(*j._fit)}):
                    return real(j, p, t)
            return shift
        drops = (lambda a, b, c, d: (a, b, c * 0.0, d), lambda a, b, c, d: (a, zero, c, [x * 0.0 for x in d]))
        for name, (low, high, p, t, cold, p_lo) in PAIRS.items():
            with self.subTest(name):
                j = join(low, high, p, t, cold, p_lo)
                got = steps(j, p_lo)
                bad = []
                for drop in drops:
                    with mock.patch.object(lj.Join, "shift", with_out(drop)):
                        bad.append(steps(j, p_lo))
                print(f"\n  [2-45 a4] {name}: worst step {got:.2e}; controls {bad[0]:.2e} (no corner), {bad[1]:.2e} (no p edge)")
                self.assertLess(got, 1e-4)
                self.assertGreater(max(bad), 10.0 * got)


class Declared(unittest.TestCase):
    """§2 (B) at load: several entries, any state, one phase in one entry only; a side without g refuses."""

    @staticmethod
    def phase(i, state, eos, **w):
        return {"id": i, "state": state, "eos": eos, "window": w}

    def two_solids(self):
        p, t = 2.0e8, 250.0
        return {"phases": [self.phase("ih_lo", "solid", {"form": "library", "library": {"name": "SeaFreeze",
                                                                                        "submodel": "Ih"}},
                                      p_min=1.0e5, p_max=p, t_min=150.0, t_max=t),
                           self.phase("ih_hi", "solid", copy.deepcopy(BY_ID["ih_cold"]["eos"]),
                                      p_min=math.nextafter(p, math.inf), p_max=4.0e8, t_min=150.0, t_max=270.0)],
                "source_joins": [{"between": ["ih_lo", "ih_hi"], "p": {"value": p}, "t": {"value": t},
                                  "t_cold": {"value": 200.0}, "power_p": {"value": 4.0}, "power_t": {"value": 4.0},
                                  "p_nodes": [[1.0e6, p, 12]], "t_nodes": 6}]}

    def test_two_solids_load(self):
        mr._source_joins(self.two_solids(), "planted.yaml")

    def test_a_phase_in_two_entries_refuses(self):
        rec = copy.deepcopy(H2O)
        rec["source_joins"].append(copy.deepcopy(rec["source_joins"][0]))
        with self.assertRaises(mr._Stop) as e:
            mr._source_joins(rec, "h2o.yaml")
        self.assertIn("in two source_joins entries", str(e.exception.stop.evidence["why"]))

    def test_a_side_without_g_refuses(self):
        """5(iii): French & Redmer's evaluator gives ρ and its derivatives but no G: refused as a join side."""
        rec = self.two_solids()
        rec["phases"][1]["eos"] = copy.deepcopy(BY_ID["vii_x"]["eos"])
        with self.assertRaises(mr._Stop) as e:
            mr._source_joins(rec, "planted.yaml")
        self.assertIn("gives no g", str(e.exception.stop.evidence["why"]))


if __name__ == "__main__":
    unittest.main()
