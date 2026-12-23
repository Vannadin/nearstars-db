# 슬롯 빈칸 2-b: 용액(소금물)과 얼음의 경계를 용매(물)의 화학 퍼텐셜로 찾음 — 선·기준 차·천체·거절·심기 (등록 slot-brine/registration-2b)
"""Slot gap 2-b (artifacts pc/ea-kernel/slot-brine/registration-2b.frozen.md, d4fef5c7): a solution meets ice where the
ice's G equals the solvent's chemical potential per kilogram, g_w = μ_w/M_w (field-only branch: h2o declares no
Ih/water1 coexistence, so neither does brine).

The record is slot test 1's brine (solver/tests/fixtures/brine_nacl_lp_test.yaml) with `library.solvent` and h2o's own Ih
phase, as a branched field record. The reference values are written here from SeaFreeze's getProp, not through the
engine's reader."""
import copy
import math
import subprocess
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import yaml
from scipy.optimize import brentq

from solver import material_library as ml
from solver import material_registry as mr
from solver import material_view as mv
from solver.tests import test_slot_brine as tb

M_W = 18.01528e-3
H2O = yaml.safe_load((Path(mr.__file__).parent / "materials" / "h2o.yaml").read_text(encoding="utf-8"))
IH = next(p for p in H2O["phases"] if p["id"] == "Ih")
SOLVENT = {"chemical_potential": "muw",
           "molar_mass": {"value": M_W, "unit": "kg/mol", "source": {"library": "SeaFreeze@1.1.0"}, "grade": "declared"}}
#: line 2: same inputs, a numerical tripwire
LINE_2 = 1.0e-3
#: line 3: 1/6 of Journaux+ 2020 Fig. 5's 0.6 K (III/V), the nearest printed scale
LINE_3 = 0.1
#: line 4: 1/10 of the m 0 offset's effect (0.08–0.13 K)
LINE_4 = 0.01
#: line 2's points (MPa); 200 MPa only where the line stays inside the brine record's 250 K window (m 0)
POINTS = {0.0: (0.1, 50.0, 100.0, 200.0), 1.0: (0.1, 50.0, 100.0), 3.0: (0.1, 50.0, 100.0)}


def record(m, solvent=SOLVENT):
    r = tb.record(m)
    if solvent is not None:
        r["phases"][0]["eos"]["library"]["solvent"] = copy.deepcopy(solvent)
    r["phases"].append(copy.deepcopy(IH))
    r["kind"], r["choice"] = "branched", "field"
    return r


def getprop(name, p, t, m=None):
    from seafreeze.seafreeze import getProp
    x = np.empty((1,), dtype=object)
    x[0] = (p / 1e6, t) if m is None else (p / 1e6, t, m)
    return getProp(x, name)


def one(a):
    return float(np.squeeze(a))


def brentq_line(p, m):
    """μ_w/M_w (getProp NaClaq_LP) = G of SeaFreeze Ih, the record's Ih at these points (55 B1)."""
    return brentq(lambda t: one(getprop("NaClaq_LP", p, t, m).muw) / M_W - one(getprop("Ih", p, t).G), 238.0, 300.0,
                  xtol=1e-10)


def field_line(view, p, liquid="brine_lp"):
    def side(t):
        got = getattr(view._field_at(p, t), "id", None)
        return 1 if got == liquid else -1 if got == "Ih" else 0
    lo, hi = 250.5, 299.0
    if (side(lo), side(hi)) != (-1, 1):
        raise AssertionError(f"no Ih → brine crossing in 250.5–299 K at {p:g} Pa: {side(lo)}, {side(hi)}")
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        lo, hi = (lo, mid) if side(mid) == 1 else (mid, hi)
    return 0.5 * (lo + hi)


_VIEWS = {}


def view(m, solvent=SOLVENT):
    key = (m, solvent is None)
    if key not in _VIEWS:
        reg = tb.registry(record(m, solvent))
        got = reg.get(tb.ID)
        if isinstance(got, mr.LoadStop):
            raise AssertionError(f"the 2-b record does not load: {got}")
        _VIEWS[key] = mv.RecordView(got, 0.0)
    return _VIEWS[key]


class Line(unittest.TestCase):
    def test_2_field_line_is_the_solvent_s(self):
        for m, ps in POINTS.items():
            for p in ps:
                with self.subTest(m=m, p=p):
                    self.assertLess(abs(field_line(view(m), p * 1e6) - brentq_line(p * 1e6, m)), LINE_2)

    def test_3_against_seafreeze_phase_lines(self):
        """The reference check of line 3. The engine's Ih and phase_lines' Ih are both SeaFreeze Ih here, so this checks
        the engine's path and the LP fit against SeaFreeze's LP+HP blend, not the reference states (55 B1)."""
        from seafreeze.phaselines import phase_lines
        for m in (0.0, 1.0, 3.0):
            r = phase_lines("Ih", "NaClaq", m=m, segment="stable")
            pp, tt = np.asarray(r.P, float).ravel(), np.asarray(r.T, float).ravel()
            o = np.argsort(pp)
            for p in POINTS[m]:
                with self.subTest(m=m, p=p):
                    self.assertLess(abs(field_line(view(m), p * 1e6) - float(np.interp(p, pp[o], tt[o]))), LINE_3)

    def test_4_m0_carries_the_two_sources_offset(self):
        """At m 0 the brine line sits off the water1–Ih line by (g_w − G_water1)/Δs: the sources' own offset, carried."""
        lib = next(p for p in view(0.0).phases if p.id == "brine_lp").library
        for p in (1e5, 50e6, 100e6, 200e6):
            with self.subTest(p=p):
                tw = brentq(lambda t: one(getprop("water1", p, t).G) - one(getprop("Ih", p, t).G), 248.0, 290.0,
                            xtol=1e-10)
                off = lib.at(p, tw)["g_w"] - one(getprop("water1", p, tw).G)
                ds = one(getprop("water1", p, tw).S) - one(getprop("Ih", p, tw).S)
                self.assertLess(abs((field_line(view(0.0), p) - tw) - off / ds), LINE_4)
                self.assertTrue(50.0 < off < 200.0, off)      # measured +96 to +144 J/kg (results)

    def test_v_w_is_seafreeze_s_partial_volume(self):
        """H3: v_w in m³/kg from ∂μ_w/∂P in J/(mol·MPa); against SeaFreeze's own Vw (cm³/mol) ×1e-6/M_w."""
        lib = next(p for p in view(1.0).phases if p.id == "brine_lp").library
        for p, t in ((1e5, 270.0), (50e6, 266.0), (100e6, 261.0)):
            with self.subTest(p=p):
                self.assertLess(abs(lib.at(p, t)["v_w"] / (one(getprop("NaClaq_LP", p, t, 1.0).Vw) * 1e-6 / M_W) - 1), 1e-6)


class Controls(unittest.TestCase):
    def test_negative_control_without_the_solvent_branch(self):
        """Drop the solvent branch (here: `choice_g` reads g): the line falls back to equal G per kg of solution. Red at m 1
        and m 3, still green at m 0: the control strikes only through the salt."""
        with mock.patch.object(ml, "choice_g", lambda s: s["g"]):
            worst = {m: max(abs(field_line(view(m), p * 1e6) - brentq_line(p * 1e6, m)) for p in POINTS[m])
                     for m in (0.0, 1.0, 3.0)}
        self.assertLess(worst[0.0], LINE_2)
        self.assertGreater(worst[1.0], 0.5)
        self.assertGreater(worst[3.0], 5.0)

    def test_plant_g_w_scaled_by_m_twice(self):
        real = ml.SolventPhase.solvent
        with mock.patch.object(ml.SolventPhase, "solvent", lambda self, p, t: dict(real(self, p, t), g_w=real(self, p, t)["g_w"] / M_W)):
            _VIEWS.clear()
            try:
                with self.assertRaises(AssertionError):
                    self.assertLess(abs(field_line(view(1.0), 50e6) - brentq_line(50e6, 1.0)), LINE_2)
            finally:
                _VIEWS.clear()

    def test_plant_v_w_times_1e6(self):
        """H3's slip turns the v_w check red. (Field-only branch: v_w feeds no crossing, so the check is its guard.)"""
        lib = next(p for p in view(1.0).phases if p.id == "brine_lp").library
        bad = lib.at(50e6, 266.0)["v_w"] * 1e6
        self.assertGreater(abs(bad / (one(getprop("NaClaq_LP", 50e6, 266.0, 1.0).Vw) * 1e-6 / M_W) - 1), 1e-6)

    def test_plant_g_w_without_v_w_and_s_w(self):
        with self.assertRaisesRegex(ValueError, "g_w without v_w and s_w"):
            ml.solvent_gvs({"g": 1.0, "rho": 1000.0, "s": 1.0, "g_w": 2.0})


class Refusals(unittest.TestCase):
    def _stop(self, rec):
        got = tb.registry(rec).get(tb.ID)
        self.assertIsInstance(got, mr.LoadStop)
        return got

    def test_7_unknown_chemical_potential_key(self):
        got = self._stop(record(1.0, dict(SOLVENT, chemical_potential="mu_nonexistent")))
        self.assertEqual(got.id, "material.library_solvent")
        self.assertIn("mu_nonexistent", got.evidence["why"])

    def test_7_molar_mass_unit(self):
        got = self._stop(record(1.0, dict(SOLVENT, molar_mass=dict(SOLVENT["molar_mass"], unit="g/mol"))))
        self.assertEqual(got.id, "material.library_solvent")

    def test_7_joined_solution_refused(self):
        self.assertIn("joined", ml.check_solvent({"name": "SeaFreeze", "submodel": "NaCl_aq_LP_2026",
                                                  "fixed": {"m": {"value": 1.0, "unit": "mol/kg"}},
                                                  "solvent": SOLVENT}, joined=True))


class Static(unittest.TestCase):
    def test_6_no_solver_line_names_the_solute(self):
        """At base 300cfdd7 the grep gives exactly one hit, material_library.py:173 (2-45's comment); the same one here."""
        root = Path(mr.__file__).resolve().parent.parent
        out = subprocess.run(["git", "grep", "-in", "-E", "nacl|muw|salinit", "--", "solver/*.py", ":!solver/tests"],
                             cwd=root, capture_output=True, text=True).stdout.splitlines()
        self.assertEqual(len(out), 1, out)
        self.assertIn("solver/material_library.py:", out[0])
        self.assertIn("NaCl_aq_LP_2026's", out[0])


class Body(unittest.TestCase):
    def test_5_6_an_ih_shell_over_a_brine_ocean(self):
        """m 1, top 268 K: Ih at the top, brine below; the crossing in the column lies on line 2's curve (1e-3 K)."""
        from solver import context
        from solver import solve as sv
        reg = tb.registry(record(1.0))
        b = tb.body(t=268.0)
        ans = sv.solve(b, registry=reg)[0]
        r = next(q.point for q in ans.quantities if q.key == "radius")
        got = sv._views(b, r, registry=reg)
        o = sv.inward(b, got[0] if isinstance(got, tuple) else got, r, context.Options())
        nodes = [(y[1], y[3], abs(1.0 / (4.0 * math.pi * y[0] ** 2 * d[0]))) for _m, y, d in o.profiles["ocean"]]
        ice = [n for n in nodes if n[2] < 950.0]
        brine = [n for n in nodes if n[2] > 1000.0]
        self.assertTrue(ice and brine, nodes)
        self.assertLess(max(n[0] for n in ice), min(n[0] for n in brine))      # ice above, brine below
        last_ice, first_brine = max(ice), min(brine)
        for p, t, _rho in (last_ice, first_brine):
            with self.subTest(p=p):
                self.assertLess(abs(t - brentq_line(p, 1.0)), LINE_2)


if __name__ == "__main__":
    unittest.main()
